"""DeckSystem desktop application."""

import logging
import queue
import sqlite3
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

from db.deck_db import DeckDatabase
from deck_colors import COLOR_GROUPS, sort_decks
from deck_import import parse_deck, parse_text
from visualization import ScryfallClient, copy_variants, export_copies, render_card, _image_url
from mtg_theme import configure_professional_dark_theme, style_text_widget, style_listbox_widget


MARK_COLORS = {"Red": "#ff0000", "Blue": "#0000ff", "White": "#ffffff", "Yellow": "#ffff00"}


def mark_color_label(color):
    return next((name for name, value in MARK_COLORS.items() if value == color.lower()),
                f"Existing ({color})")


class DeckApp(tk.Tk):
    def __init__(self, database):
        super().__init__()
        self.title("DeckSystem")
        self.geometry("1180x760")
        self.minsize(900, 600)
        
        # Apply professional dark theme
        self.style, self.colors = configure_professional_dark_theme(self)
        self.configure(background=self.colors['bg_dark'])
        
        self.database = database
        self.client = ScryfallClient(database.path.parent / "cache")
        self.deck_list_baseline = ""
        self.deck_sort_column = "name"
        self.deck_sort_descending = False
        self.card_sort_column = "deck_count"
        self.card_sort_descending = False
        self.selected_deck_id = None
        self.image = None
        self.pool_image = False
        self.variants = []
        self.loaded_card = None
        self.preview_image = None
        self.memberships = []
        self.groups = []
        self.generation = 0
        self.busy = False
        self.results = queue.Queue()
        self._build()
        self.refresh_decks()
        self.refresh_cards()
        self.poll_id = self.after(100, self._poll_results)
        self.protocol("WM_DELETE_WINDOW", self.close_window)

    def destroy(self):
        self.after_cancel(self.poll_id)
        super().destroy()

    def close_window(self):
        if self._confirm_discard_card_edits():
            self.destroy()

    def report_callback_exception(self, exception, value, traceback):
        logging.error("Application callback failed", exc_info=(exception, value, traceback))
        messagebox.showerror("DeckSystem error", str(value), parent=self)

    def _build(self):
        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=10, pady=10)
        decks_tab = ttk.Frame(notebook, padding=10)
        cards_tab = ttk.Frame(notebook, padding=10)
        stats_tab = ttk.Frame(notebook, padding=10)
        notebook.add(decks_tab, text="Decks")
        notebook.add(cards_tab, text="Card images")
        notebook.add(stats_tab, text="Stats")
        self._build_decks(decks_tab)
        self._build_cards(cards_tab)
        self._build_stats(stats_tab)
        notebook.bind("<<NotebookTabChanged>>",
                      lambda _event: self.refresh_stats() if notebook.select() == str(stats_tab) else None)

    def _build_stats(self, parent):
        self.stats_values = {}
        for row, (key, label) in enumerate((
                ("deck_count", "Decks"),
                ("deck_cards", "Cards across deck lists"),
                ("physical_cards", "Physical cards to carry"),
                ("cards_saved", "Cards saved by sharing"))):
            ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 30), pady=8)
            value = tk.StringVar(value="—")
            self.stats_values[key] = value
            ttk.Label(parent, textvariable=value).grid(row=row, column=1, sticky="w", pady=8)
        ttk.Label(parent, text="Counts saved deck lists and separate deck-specific copies.",
                  wraplength=500).grid(row=4, column=0, columnspan=2, sticky="w", pady=8)
        ttk.Button(parent, text="Refresh", command=self.refresh_stats).grid(row=5, column=0, sticky="w", pady=8)

    def refresh_stats(self):
        stats = self.database.statistics()
        for key, value in self.stats_values.items():
            value.set(f"{getattr(stats, key):,}")

    def _build_decks(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.columnconfigure(1, weight=1)
        parent.rowconfigure(1, weight=1)
        self.deck_search = tk.StringVar()
        ttk.Label(parent, text="Search deck name or color:").grid(row=0, column=0, sticky="w")
        entry = ttk.Entry(parent, textvariable=self.deck_search)
        entry.grid(row=0, column=0, sticky="ew", padx=(170, 8))
        self.deck_search.trace_add("write", lambda *_: self.refresh_decks())
        self.deck_tree = ttk.Treeview(parent, columns=("color", "slot", "mark"), show="tree headings")
        self.deck_tree.heading("#0", text="Deck", command=lambda: self.sort_deck_list("name"))
        self.deck_tree.heading("color", text="Deck color", command=lambda: self.sort_deck_list("color"))
        self.deck_tree.heading("slot", text="Slot", command=lambda: self.sort_deck_list("slot"))
        self.deck_tree.heading("mark", text="Mark color")
        self.deck_tree.column("#0", width=150)
        for column in ("color", "slot", "mark"):
            self.deck_tree.column(column, width=90)
        self.deck_tree.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=8)
        self.deck_tree.bind("<<TreeviewSelect>>", self.select_deck)
        form = ttk.LabelFrame(parent, text="Deck details", padding=10)
        form.grid(row=0, column=1, rowspan=2, sticky="nsew")
        form.columnconfigure(1, weight=1)
        form.rowconfigure(6, weight=1)
        self.deck_name = tk.StringVar()
        self.deck_color = tk.StringVar()
        self.mark_color = tk.StringVar(value="Red")
        self.slot = tk.StringVar(value="Right 1")
        ttk.Label(form, text="Name").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.deck_name).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Label(form, text="Deck color").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Combobox(form, textvariable=self.deck_color, values=COLOR_GROUPS).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Label(form, text="Slot").grid(row=2, column=0, sticky="w", pady=4)
        slots = [f"{edge} {number}" for edge in ("Right", "Left") for number in range(1, 33)]
        ttk.Combobox(form, textvariable=self.slot, values=slots, state="readonly").grid(row=2, column=1, sticky="ew")
        ttk.Label(form, text="Mark color").grid(row=3, column=0, sticky="w", pady=4)
        self.mark_selector = ttk.Combobox(form, textvariable=self.mark_color,
                                          values=tuple(MARK_COLORS), state="readonly")
        self.mark_selector.grid(row=3, column=1, sticky="ew")
        ttk.Button(form, text="Choose card list...", command=self.choose_list).grid(row=4, column=0, columnspan=2, sticky="w", pady=5)
        self.list_status = tk.StringVar(value="Enter one quantity and card name per line, or import a list.")
        ttk.Label(form, textvariable=self.list_status, wraplength=400).grid(row=5, column=0, columnspan=2, sticky="w")
        self.deck_contents = tk.Text(form, height=10, width=40, wrap="none", undo=True)
        style_text_widget(self.deck_contents, self.colors)
        self.deck_contents.grid(row=6, column=0, columnspan=2, sticky="nsew", pady=8)
        buttons = ttk.Frame(form)
        buttons.grid(row=7, column=0, columnspan=2, sticky="w")
        ttk.Button(buttons, text="New", command=self.new_deck).pack(side="left", padx=(0, 5))
        ttk.Button(buttons, text="Save", command=self.save_deck).pack(side="left", padx=5)
        ttk.Button(buttons, text="Delete", command=self.delete_deck).pack(side="left", padx=5)

    def _build_cards(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.columnconfigure(1, weight=2)
        parent.rowconfigure(0, weight=1)
        controls = ttk.Frame(parent)
        controls.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        controls.columnconfigure(0, weight=1)
        controls.rowconfigure(7, weight=1)
        ttk.Label(controls, text="Search saved card names:").grid(row=0, column=0, sticky="w")
        self.card_search = tk.StringVar()
        ttk.Entry(controls, textvariable=self.card_search).grid(row=1, column=0, sticky="ew")
        ttk.Label(controls, text="Show:").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.card_filter = tk.StringVar(value="All cards")
        self.filter_selector = ttk.Combobox(controls, textvariable=self.card_filter, state="readonly",
                                            values=("All cards", "Pool", "Pool by deck", "Non-pool by deck"))
        self.filter_selector.grid(row=3, column=0, sticky="ew")
        ttk.Label(controls, text="Sort by:").grid(row=4, column=0, sticky="w", pady=(8, 0))
        sort_buttons = ttk.Frame(controls)
        sort_buttons.grid(row=5, column=0, sticky="ew")
        sort_buttons.columnconfigure(0, weight=1)
        sort_buttons.columnconfigure(1, weight=1)
        ttk.Button(sort_buttons, text="Deck Count", command=lambda: self.sort_cards("deck_count")).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ttk.Button(sort_buttons, text="Name", command=lambda: self.sort_cards("name")).grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ttk.Label(controls, text="Deck for deck-specific views:").grid(row=6, column=0, sticky="w", pady=(8, 0))
        self.card_deck = tk.StringVar()
        self.deck_selector = ttk.Combobox(controls, textvariable=self.card_deck, state="disabled")
        self.deck_selector.grid(row=6, column=0, sticky="ew")
        self.card_rows = []
        self.card_list = tk.Listbox(controls, exportselection=False)
        style_listbox_widget(self.card_list, self.colors)
        self.card_list.grid(row=7, column=0, sticky="nsew", pady=8)
        self.card_list.bind("<<ListboxSelect>>", self.card_selected)
        ttk.Label(controls, text="Pool = shared copies used in 2+ decks. Brackets show total deck count.",
                  wraplength=320).grid(row=9, column=0, sticky="w")
        self.card_search.trace_add("write", lambda *_: self.refresh_cards())
        self.card_filter.trace_add("write", lambda *_: self.filter_changed())
        self.card_deck.trace_add("write", lambda *_: self.refresh_cards())
        side = ttk.Frame(parent)
        side.grid(row=0, column=1, sticky="nsew")
        side.columnconfigure(0, weight=1)
        side.rowconfigure(5, weight=1)
        ttk.Label(side, text="First-time image lookup sends the selected card name to Scryfall and requires internet.",
                  wraplength=600).grid(row=0, column=0, sticky="w")
        buttons = ttk.Frame(side)
        buttons.grid(row=1, column=0, sticky="w", pady=5)
        self.export_button = ttk.Button(buttons, text="Export selected group...", command=self.export_images, state="disabled")
        self.export_button.pack(side="left", padx=(0, 5))
        self.retry_button = ttk.Button(buttons, text="Retry image", command=self.group_changed, state="disabled")
        self.retry_button.pack(side="left")
        self.image_status = tk.StringVar(value="Select a card to view its image.")
        ttk.Label(side, textvariable=self.image_status, wraplength=600).grid(row=2, column=0, sticky="w")
        group_frame = ttk.Frame(side)
        group_frame.grid(row=3, column=0, sticky="ew")
        ttk.Label(group_frame, text="Copies:").pack(side="left")
        self.group_selector = ttk.Combobox(group_frame, state="readonly", width=28)
        self.group_selector.pack(side="left", padx=5)
        self.group_selector.bind("<<ComboboxSelected>>", self.group_changed)
        self.printing_button = ttk.Button(group_frame, text="Choose printing...", command=self.choose_printing, state="disabled")
        self.printing_button.pack(side="left", padx=5)
        self.reset_printing_button = ttk.Button(group_frame, text="Default printing", command=self.reset_printing, state="disabled")
        self.reset_printing_button.pack(side="left")
        unique_frame = ttk.Frame(side)
        unique_frame.grid(row=4, column=0, sticky="ew", pady=5)
        ttk.Label(unique_frame, text="Deck:").pack(side="left")
        self.unique_deck = ttk.Combobox(unique_frame, state="readonly", width=25)
        self.unique_deck.pack(side="left", padx=5)
        self.unique_deck.bind("<<ComboboxSelected>>", self.unique_deck_changed)
        self.unique_flag = tk.BooleanVar()
        self.unique_check = ttk.Checkbutton(unique_frame, text="Separate deck-specific copies",
                                            variable=self.unique_flag, command=self.set_unique)
        self.unique_check.pack(side="left")
        self.unique_check.configure(state="disabled")
        content = ttk.Frame(side)
        content.grid(row=5, column=0, sticky="nsew", pady=5)
        content.columnconfigure(1, weight=1)
        content.rowconfigure(0, weight=1)
        self.variant_list = tk.Listbox(content, width=25, height=8, exportselection=False)
        self.variant_list.grid(row=0, column=0, sticky="ns", padx=(0, 8))
        self.variant_list.bind("<<ListboxSelect>>", self.show_variant)
        self.preview = ttk.Label(content, anchor="center")
        self.preview.grid(row=0, column=1, sticky="nsew")
        ttk.Label(side, text="Card images and data: Scryfall / Wizards of the Coast. Multi-faced cards show the first face.",
                  wraplength=600).grid(row=6, column=0, sticky="w")

    def _display_cards(self, cards, saved=True):
        self.deck_contents.delete("1.0", "end")
        self.deck_contents.insert("1.0", "\n".join(f"{quantity} {name}" for name, quantity in cards))
        self.deck_contents.edit_reset()
        if saved:
            self.deck_list_baseline = self.deck_contents.get("1.0", "end-1c")

    def _card_list_changed(self):
        return self.deck_contents.get("1.0", "end-1c") != self.deck_list_baseline

    def _confirm_discard_card_edits(self):
        return not self._card_list_changed() or messagebox.askyesno(
            "Discard card list changes?",
            "The card list has unsaved changes. Discard them?", parent=self)

    def choose_list(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("Deck lists", "*.txt *.csv"), ("Text files", "*.txt"), ("CSV files", "*.csv")])
        if not path:
            return
        try:
            cards = parse_deck(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Invalid deck list", str(exc), parent=self)
            return
        if not self._confirm_discard_card_edits():
            return
        self.list_status.set(f"Ready to save: {Path(path).name} ({sum(cards.values())} cards).")
        self._display_cards(cards.items(), saved=False)

    def refresh_decks(self):
        selected = str(self.selected_deck_id) if self.selected_deck_id is not None else None
        self.deck_tree.delete(*self.deck_tree.get_children())
        decks = sort_decks(self.database.decks(self.deck_search.get()),
                           self.deck_sort_column, self.deck_sort_descending)
        for column, title, tree_column in (("name", "Deck", "#0"), ("color", "Deck color", "color"), ("slot", "Slot", "slot")):
            indicator = (" ▼" if self.deck_sort_descending else " ▲") if self.deck_sort_column == column else ""
            self.deck_tree.heading(tree_column, text=title + indicator)
        for deck in decks:
            side = "Left" if deck.position <= 32 else "Right"
            number = (deck.position - 1) % 32 + 1
            self.deck_tree.insert("", "end", iid=str(deck.deck_id), text=deck.name,
                                  values=(deck.color, f"{side} {number}", mark_color_label(deck.mark_color)))
        if selected and self.deck_tree.exists(selected):
            self.deck_tree.selection_set(selected)
        decks = self.database.decks()
        self.card_deck_ids = {deck.name: deck.deck_id for deck in decks}
        self.deck_selector.configure(values=tuple(self.card_deck_ids))
        if self.card_deck.get() not in self.card_deck_ids:
            self.card_deck.set("")

    def sort_deck_list(self, column):
        if self.deck_sort_column == column:
            self.deck_sort_descending = not self.deck_sort_descending
        else:
            self.deck_sort_column = column
            self.deck_sort_descending = False
        self.refresh_decks()

    def select_deck(self, _event=None):
        selection = self.deck_tree.selection()
        if not selection:
            return
        deck_id = int(selection[0])
        if deck_id == self.selected_deck_id:
            return
        if not self._confirm_discard_card_edits():
            if self.selected_deck_id is not None and self.deck_tree.exists(str(self.selected_deck_id)):
                self.deck_tree.selection_set(str(self.selected_deck_id))
            else:
                self.deck_tree.selection_remove(selection)
            return
        deck = next((d for d in self.database.decks() if d.deck_id == deck_id), None)
        if deck is None:
            return
        self.selected_deck_id = deck_id
        self.deck_name.set(deck.name)
        self.deck_color.set(deck.color)
        self._set_mark_color(deck.mark_color)
        self.slot.set(f'{"Left" if deck.position <= 32 else "Right"} {(deck.position - 1) % 32 + 1}')
        self.list_status.set("Edit cards below or import a list, then save.")
        self._display_cards(self.database.deck_cards(deck_id))

    def new_deck(self):
        if not self._confirm_discard_card_edits():
            return
        self.deck_tree.selection_remove(self.deck_tree.selection())
        self.selected_deck_id = None
        self.deck_name.set("")
        self.deck_color.set("")
        self._set_mark_color(MARK_COLORS["Red"])
        self.slot.set("Right 1")
        self.list_status.set("Enter one quantity and card name per line, or import a list.")
        self._display_cards([])

    def save_deck(self):
        try:
            cards = None
            if self.selected_deck_id is None or self._card_list_changed():
                cards = parse_text(self.deck_contents.get("1.0", "end-1c"))
            side, number = self.slot.get().split()
            position = int(number) + (32 if side == "Right" else 0)
            selected_color = self.mark_color.get()
            if selected_color in MARK_COLORS:
                color = MARK_COLORS[selected_color]
            elif self.selected_deck_id is not None:
                deck = next((d for d in self.database.decks() if d.deck_id == self.selected_deck_id), None)
                if deck is None or selected_color != mark_color_label(deck.mark_color):
                    raise ValueError("Select a valid mark color.")
                color = deck.mark_color
            else:
                raise ValueError("Select a valid mark color.")
            deck_id = self.database.save_deck(self.deck_name.get(), self.deck_color.get(),
                                              position, color,
                                              cards, self.selected_deck_id)
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showerror("Could not save deck", str(exc), parent=self)
            return
        self.selected_deck_id = deck_id
        self._display_cards(self.database.deck_cards(deck_id))
        self.refresh_decks()
        self.refresh_cards()
        self.list_status.set("Deck saved.")

    def _set_mark_color(self, color):
        label = mark_color_label(color)
        values = tuple(MARK_COLORS)
        if label not in MARK_COLORS:
            values += (label,)
        self.mark_selector.configure(values=values)
        self.mark_color.set(label)

    def delete_deck(self):
        if self.selected_deck_id is None:
            messagebox.showinfo("Delete deck", "Select a deck first.", parent=self)
            return
        if not messagebox.askyesno("Delete deck", f"Delete {self.deck_name.get()}?", parent=self):
            return
        try:
            self.database.delete_deck(self.selected_deck_id)
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showerror("Could not delete deck", str(exc), parent=self)
            return
        self.deck_list_baseline = self.deck_contents.get("1.0", "end-1c")
        self.new_deck()
        self.refresh_decks()
        self.refresh_cards()

    def refresh_cards(self):
        selection = self.card_list.curselection()
        selected_name = self.card_rows[selection[0]].name if selection and selection[0] < len(self.card_rows) else None
        view = self.card_filter.get()
        deck_id = self.card_deck_ids.get(self.card_deck.get())
        by_deck = view in ("Pool by deck", "Non-pool by deck")
        if by_deck and deck_id is None:
            self.card_rows = []
        else:
            pool = True if view in ("Pool", "Pool by deck") else False if view == "Non-pool by deck" else None
            self.card_rows = self.database.card_summaries(self.card_search.get(), pool,
                                                          deck_id if by_deck else None)
        # Sort the cards based on current sort settings
        self._sort_card_rows()
        self.card_list.delete(0, "end")
        for index, card in enumerate(self.card_rows):
            self.card_list.insert("end", f"{card.name}  [{card.deck_count}] {'(pool)' if card.in_pool else ''}")
            if card.name == selected_name:
                self.card_list.selection_set(index)
        self.card_selected()

    def _sort_card_rows(self):
        """Sort card_rows based on current sort column and direction."""
        if self.card_sort_column == "name":
            self.card_rows = sorted(self.card_rows, 
                                   key=lambda card: (card.name.lower(), card.deck_count),
                                   reverse=self.card_sort_descending)
        else:  # deck_count
            self.card_rows = sorted(self.card_rows,
                                   key=lambda card: (-card.deck_count, card.name.lower()),
                                   reverse=self.card_sort_descending)

    def sort_cards(self, column):
        """Toggle sort column and direction for cards."""
        if self.card_sort_column == column:
            self.card_sort_descending = not self.card_sort_descending
        else:
            self.card_sort_column = column
            self.card_sort_descending = False
        self.refresh_cards()

    def filter_changed(self):
        self.deck_selector.configure(state="readonly" if self.card_filter.get() in
                                     ("Pool by deck", "Non-pool by deck") else "disabled")
        self.refresh_cards()

    def card_selected(self, _event=None):
        self.invalidate_image()
        self.memberships = []
        self.groups = []
        self.group_selector.set("")
        self.group_selector.configure(values=())
        self.unique_deck.set("")
        self.unique_deck.configure(values=())
        self.unique_check.configure(state="disabled")
        self.printing_button.configure(state="disabled")
        self.reset_printing_button.configure(state="disabled")
        selection = self.card_list.curselection()
        if selection:
            name = self.card_rows[selection[0]].name
            self.memberships = self.database.memberships(name)
            if not self.memberships:
                self.image_status.set("This card is no longer in any deck.")
                return
            self.unique_deck.configure(values=[m.deck.name for m in self.memberships])
            deck_name = self.card_deck.get() if self.card_filter.get() in ("Pool by deck", "Non-pool by deck") else ""
            deck_index = next((i for i, member in enumerate(self.memberships)
                               if member.deck.name == deck_name), 0)
            self.unique_deck.current(deck_index)
            self.unique_deck_changed()
            shared = [m for m in self.memberships if not m.unique_printing]
            if shared:
                self.groups.append(("Shared copies", shared, self.database.shared_printing(name)))
            for membership in self.memberships:
                if membership.unique_printing:
                    self.groups.append((f"Deck only: {membership.deck.name}", [membership], membership.printing_id))
            self.group_selector.configure(values=[group[0] for group in self.groups])
            target = 0
            if self.card_filter.get() == "Non-pool by deck":
                deck_name = self.card_deck.get()
                target = next((i for i, group in enumerate(self.groups)
                               if group[0] == f"Deck only: {deck_name}"), 0)
            self.group_selector.current(target)
            self.printing_button.configure(state="normal")
            self.reset_printing_button.configure(state="normal")
            self.group_changed()

    def unique_deck_changed(self, _event=None):
        selected = self.unique_deck.current()
        self.unique_check.configure(state="normal" if 0 <= selected < len(self.memberships) else "disabled")
        self.unique_flag.set(self.memberships[selected].unique_printing if 0 <= selected < len(self.memberships) else False)

    def set_unique(self):
        selection = self.card_list.curselection()
        index = self.unique_deck.current()
        if not selection or not 0 <= index < len(self.memberships):
            return
        member = self.memberships[index]
        try:
            self.database.set_deck_printing(self.card_rows[selection[0]].name, member.deck.deck_id,
                                            self.unique_flag.get(), member.printing_id)
        except (ValueError, sqlite3.Error) as exc:
            self.unique_flag.set(member.unique_printing)
            messagebox.showerror("Could not update deck-specific copies", str(exc), parent=self)
            return
        self.refresh_cards()

    def group_changed(self, _event=None):
        index = self.group_selector.current()
        selection = self.card_list.curselection()
        if not selection or not 0 <= index < len(self.groups):
            return
        self.invalidate_image()
        name = self.card_rows[selection[0]].name
        _, memberships, printing_id = self.groups[index]
        self.pool_image = (self.groups[index][0] == "Shared copies"
                           and bool(self.database.card_summaries(name, in_pool=True)))
        self.image_status.set(f"Loading {name}...")
        self._start_image_load(self.generation, name, copy_variants(memberships), printing_id)

    def _save_printing(self, printing_id):
        selection = self.card_list.curselection()
        index = self.group_selector.current()
        if not selection or not 0 <= index < len(self.groups):
            return
        name = self.card_rows[selection[0]].name
        group_name, members, _ = self.groups[index]
        try:
            if group_name == "Shared copies":
                self.database.set_shared_printing(name, printing_id)
            else:
                self.database.set_deck_printing(name, members[0].deck.deck_id, True, printing_id)
        except (ValueError, sqlite3.Error) as exc:
            messagebox.showerror("Could not save printing", str(exc), parent=self)
            return
        self.groups[index] = (group_name, members, printing_id)
        self.group_changed()

    def reset_printing(self):
        self._save_printing(None)

    def choose_printing(self):
        selection = self.card_list.curselection()
        if not selection:
            return
        name = self.card_rows[selection[0]].name
        generation = self.generation
        group_index = self.group_selector.current()
        self.image_status.set(f"Loading printings for {name}...")

        def loaded(printings):
            if generation != self.generation or group_index != self.group_selector.current():
                return
            available = [p for p in printings if "paper" in p.get("games", [])
                         and p.get("image_status") not in ("missing", "placeholder")
                         and _image_url(p) and p.get("id")]
            if not available:
                messagebox.showinfo("Choose printing", "No paper printings with images were found.", parent=self)
                return
            available.sort(key=lambda p: (p.get("released_at", ""), p.get("set_name", ""), p.get("collector_number", "")))
            dialog = tk.Toplevel(self)
            dialog.title(f"Choose printing: {name}")
            dialog.transient(self)
            dialog.geometry("650x450")
            ttk.Label(dialog, text="Select a printing for the current copies group:").pack(anchor="w", padx=8, pady=5)
            listing = tk.Listbox(dialog, exportselection=False)
            listing.pack(fill="both", expand=True, padx=8)
            for printing in available:
                listing.insert("end", f"{printing.get('released_at', '?')}  |  {printing.get('set_name', '?')} "
                               f"({printing.get('set', '?').upper()}) #{printing.get('collector_number', '?')}  "
                               f"| {printing.get('lang', '?')}  |  {printing.get('id')}")

            def choose():
                selected = listing.curselection()
                if not selected:
                    messagebox.showinfo("Choose printing", "Select a printing first.", parent=dialog)
                    return
                if generation != self.generation or group_index != self.group_selector.current():
                    dialog.destroy()
                    messagebox.showerror("Choose printing", "Card or group changed; select a printing again.", parent=self)
                    return
                printing_id = available[selected[0]]["id"]
                dialog.destroy()
                self._save_printing(printing_id)

            ttk.Button(dialog, text="Use selected printing", command=choose).pack(pady=8)
            dialog.grab_set()
            self.image_status.set(f"Choose a printing for {name}.")

        def failed(error):
            if generation == self.generation:
                self.image_status.set(f"Could not load printings for {name}.")
                messagebox.showerror("Printing lookup failed", str(error), parent=self)

        self._run_background(lambda: self.client.printings(name), loaded, failed, image_load=True)

    def invalidate_image(self):
        self.generation += 1
        self.image = None
        self.loaded_card = None
        self.variants = []
        self.variant_list.delete(0, "end")
        self.preview.configure(image="")
        self.preview_image = None
        self.export_button.configure(state="disabled")
        self.retry_button.configure(state="disabled")
        self.image_status.set("Select a card to view its image.")

    def _run_background(self, work, success, failure=None, image_load=False):
        if not image_load:
            self.busy = True
            self.export_button.configure(state="disabled")

        def run():
            try:
                self.results.put((success, work(), None, failure, image_load))
            except Exception as exc:
                logging.exception("Background operation failed")
                self.results.put((success, None, exc, failure, image_load))

        threading.Thread(target=run, daemon=True).start()

    def _poll_results(self):
        try:
            callback, result, error, failure, image_load = self.results.get_nowait()
        except queue.Empty:
            pass
        else:
            if not image_load:
                self.busy = False
            if error is not None:
                if failure is not None:
                    failure(error)
                else:
                    self.image_status.set("Operation failed.")
                    messagebox.showerror("Card image error", str(error), parent=self)
            else:
                callback(result)
            if not self.busy and self.image is not None:
                self.export_button.configure(state="normal")
        self.poll_id = self.after(100, self._poll_results)

    def _start_image_load(self, generation, name, variants, printing_id=None):
        def loaded(result):
            if generation != self.generation:
                return
            self.image, printing = result
            self.loaded_card = name
            self.variants = variants
            for start, count, _marks in variants:
                end = start + count - 1
                self.variant_list.insert("end", f"Copies {start}–{end} ({count})")
            self.variant_list.selection_set(0)
            self.show_variant()
            self.image_status.set(f"{name}: {printing.get('set_name', 'Unknown set')}, released {printing['released_at']}.")

        def failed(error):
            if generation == self.generation:
                self.image_status.set(f"Could not load {name}. Select it again to retry.")
                self.retry_button.configure(state="normal")
                messagebox.showerror("Card image error", str(error), parent=self)

        work = (lambda: self.client.card_image(name, printing_id)) if printing_id else (lambda: self.client.card_image(name))
        self._run_background(work, loaded, failed, image_load=True)

    def show_variant(self, _event=None):
        selection = self.variant_list.curselection()
        if not selection or self.image is None:
            return
        image = render_card(self.image, self.variants[selection[0]][2], pool=self.pool_image)
        image.thumbnail((460, 570))
        self.preview_image = ImageTk.PhotoImage(image)
        self.preview.configure(image=self.preview_image)

    def export_images(self):
        if self.image is None or self.loaded_card is None:
            return
        directory = filedialog.askdirectory(parent=self, title="Choose export folder")
        if not directory:
            return
        name, image, variants = self.loaded_card, self.image, self.variants
        group = self.groups[self.group_selector.current()][0]
        export_name = name if group == "Shared copies" else f"{name} - {group}"
        self.image_status.set(f"Exporting copies of {name}...")

        def exported(paths):
            self.image_status.set(f"Exported {len(paths)} copies of {name} to {directory}.")
            messagebox.showinfo("Export complete", self.image_status.get(), parent=self)

        pool = self.pool_image
        self._run_background(lambda: export_copies(directory, export_name, image, variants, pool=pool), exported)


def main():
    logging.basicConfig(level=logging.INFO)
    try:
        database = DeckDatabase()
        app = DeckApp(database)
        app.mainloop()
    except (OSError, sqlite3.Error, ValueError, tk.TclError) as exc:
        logging.exception("Unable to start DeckSystem")
        try:
            messagebox.showerror("Unable to start DeckSystem", str(exc))
        except tk.TclError:
            print(f"Unable to start DeckSystem: {exc}")


if __name__ == "__main__":
    main()
