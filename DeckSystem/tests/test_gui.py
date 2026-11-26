import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from app import DeckApp, MARK_COLORS
from db.deck_db import DeckDatabase
from PIL import Image


class DeckColorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = DeckDatabase(Path(self.temp.name) / "decks.db")
        try:
            self.app = DeckApp(self.db)
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.addCleanup(self.app.destroy)
        self.app.update()

    def test_dropdown_and_legacy_color_round_trip(self):
        deck_id = self.db.save_deck("Legacy", "Blue", 1, "#aabbcc", {"Island": 1})
        self.app.refresh_decks()
        self.app.deck_tree.selection_set(str(deck_id))
        self.app.select_deck()
        self.assertEqual(self.app.mark_color.get(), "Existing (#aabbcc)")
        self.app.deck_color.set("Green")
        self.app.save_deck()
        self.assertEqual(self.db.decks()[0].mark_color, "#aabbcc")
        for label, color in MARK_COLORS.items():
            with self.subTest(color=label):
                self.app.mark_color.set(label)
                self.app.save_deck()
                self.assertEqual(self.db.decks()[0].mark_color, color)
        self.app.new_deck()
        self.assertEqual(self.app.mark_color.get(), "Red")
        self.assertEqual(tuple(self.app.mark_selector["values"]), ("Red", "Blue", "White", "Yellow"))

    def test_stats_update_when_opened_and_refreshed(self):
        notebook = next(widget for widget in self.app.winfo_children() if isinstance(widget, tk.ttk.Notebook))
        notebook.select(2)
        self.app.update()
        self.assertEqual([self.app.stats_values[key].get() for key in
                          ("deck_count", "deck_cards", "physical_cards", "cards_saved")],
                         ["0", "0", "0", "0"])
        self.db.save_deck("Alpha", "Blue", 1, "#ff0000", {"Island": 3})
        self.db.save_deck("Beta", "Blue", 2, "#ff0000", {"Island": 2})
        self.app.refresh_stats()
        self.assertEqual([self.app.stats_values[key].get() for key in
                          ("deck_count", "deck_cards", "physical_cards", "cards_saved")],
                         ["2", "5", "3", "2"])
        notebook.select(0)
        self.db.delete_deck(self.db.decks()[1].deck_id)
        notebook.select(2)
        self.app.update()
        self.assertEqual(self.app.stats_values["deck_count"].get(), "1")

    def test_deck_sort_headings_search_and_unsaved_list(self):
        self.db.save_deck("Zulu", "Esper", 1, "#ff0000", {"Island": 1})
        first = self.db.save_deck("Alpha", "Blue", 42, "#ff0000", {"Island": 1})
        self.db.save_deck("Beta", "Azorius", 33, "#ff0000", {"Island": 1})
        self.db.save_deck("Custom", "My Color", 2, "#ff0000", {"Island": 1})
        self.app.refresh_decks()
        def names():
            return [self.app.deck_tree.item(item, "text") for item in self.app.deck_tree.get_children()]
        self.assertEqual(names(), ["Alpha", "Beta", "Custom", "Zulu"])
        self.app.deck_tree.selection_set(str(first))
        self.app.select_deck()
        self.app.deck_contents.insert("end", "\n1 Swamp")
        command = self.app.deck_tree.heading("slot", "command")
        self.app.tk.call(command)
        self.app.update()
        self.assertEqual(names(), ["Beta", "Alpha", "Zulu", "Custom"])
        self.assertEqual(self.app.selected_deck_id, first)
        self.assertIn("Swamp", self.app.deck_contents.get("1.0", "end-1c"))
        self.app.sort_deck_list("slot")
        self.assertEqual(names(), ["Custom", "Zulu", "Alpha", "Beta"])
        self.app.sort_deck_list("color")
        self.assertEqual(names(), ["Alpha", "Beta", "Zulu", "Custom"])
        self.app.deck_search.set("e")
        self.assertEqual(names(), ["Alpha", "Beta", "Zulu"])
        self.app.deck_search.set("")
        self.assertEqual(names(), ["Alpha", "Beta", "Zulu", "Custom"])
        self.assertIn("Swamp", self.app.deck_contents.get("1.0", "end-1c"))
        self.assertEqual(self.app.deck_sort_column, "color")

    def test_create_and_edit_card_list_preserves_retained_printings(self):
        self.app.deck_name.set("Deck")
        self.app.deck_color.set("Blue")
        self.app.deck_contents.insert("1.0", "2 Island\n1 Plains\n")
        self.app.save_deck()
        deck_id = self.db.decks()[0].deck_id
        self.assertEqual(self.db.deck_cards(deck_id), [("Island", 2), ("Plains", 1)])
        self.db.set_deck_printing("Island", deck_id, True, "printing-id")
        self.app.deck_contents.delete("1.0", "end")
        self.app.deck_contents.insert("1.0", "3 Island\n1 Swamp\n1 swamp")
        self.app.save_deck()
        reopened = DeckDatabase(self.db.path)
        self.assertEqual(reopened.deck_cards(deck_id), [("Island", 3), ("Swamp", 2)])
        island = reopened.memberships("Island")[0]
        self.assertTrue(island.unique_printing)
        self.assertEqual(island.printing_id, "printing-id")
        self.assertEqual(reopened.memberships("Plains"), [])
        self.assertFalse(self.app._card_list_changed())

    def test_invalid_card_edits_do_not_change_deck_or_metadata(self):
        deck_id = self.db.save_deck("Deck", "Blue", 1, "#ff0000", {"Island": 1})
        self.app.refresh_decks()
        self.app.deck_tree.selection_set(str(deck_id))
        self.app.select_deck()
        self.app.deck_name.set("Renamed")
        self.app.deck_contents.insert("end", "\n0 Swamp")
        with patch("app.messagebox.showerror") as error:
            self.app.save_deck()
        self.assertIn("Line 2", error.call_args.args[1])
        self.assertEqual(self.db.decks()[0].name, "Deck")
        self.assertEqual(self.db.deck_cards(deck_id), [("Island", 1)])
        self.assertTrue(self.app._card_list_changed())

    def test_import_edits_and_discard_confirmation(self):
        first = self.db.save_deck("Alpha", "Blue", 1, "#ff0000", {"Island": 1})
        second = self.db.save_deck("Beta", "Green", 2, "#00ff00", {"Forest": 1})
        self.app.refresh_decks()
        self.app.deck_tree.selection_set(str(first))
        self.app.select_deck()
        self.app.deck_contents.insert("end", "\n1 Swamp")
        with patch("app.messagebox.askyesno", return_value=False):
            self.app.deck_tree.selection_set(str(second))
            self.app.select_deck()
            self.assertEqual(self.app.selected_deck_id, first)
            self.assertIn("Swamp", self.app.deck_contents.get("1.0", "end-1c"))
            self.app.new_deck()
            self.assertEqual(self.app.selected_deck_id, first)
            self.app.close_window()
            self.assertTrue(self.app.winfo_exists())
        path = Path(self.temp.name) / "replacement.csv"
        path.write_text("qty,name\n2,Plains\n", encoding="utf-8")
        with patch("app.filedialog.askopenfilename", return_value=str(path)), \
                patch("app.messagebox.askyesno", return_value=True):
            self.app.choose_list()
        self.assertTrue(self.app._card_list_changed())
        self.app.deck_contents.insert("end", "\n1 Island")
        self.app.save_deck()
        self.assertEqual(self.db.deck_cards(first), [("Island", 1), ("Plains", 2)])
        self.app.new_deck()
        self.assertEqual(self.app.deck_contents.get("1.0", "end-1c"), "")

    def test_editing_updates_pool_by_deck(self):
        deck_id = self.db.save_deck("Alpha", "Blue", 1, "#ff0000", {"Island": 1})
        self.db.save_deck("Beta", "Green", 2, "#00ff00", {"Plains": 1})
        self.app.refresh_decks()
        self.app.deck_tree.selection_set(str(deck_id))
        self.app.select_deck()
        self.app.card_filter.set("Pool by deck")
        self.app.card_deck.set("Alpha")
        self.assertEqual(self.app.card_rows, [])
        self.app.deck_contents.delete("1.0", "end")
        self.app.deck_contents.insert("1.0", "1 Plains")
        self.app.save_deck()
        self.assertEqual([card.name for card in self.app.card_rows], ["Plains"])
        self.assertEqual(len(self.db.memberships("Plains")), 2)

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.app.update()
            if predicate():
                return
            time.sleep(0.01)
        self.fail(f"Timed out: {self.app.image_status.get()}")

    def test_select_loads_and_latest_selection_wins(self):
        self.db.save_deck("Deck", "Blue", 1, "#ff0000", {"Island": 1, "Plains": 1})
        self.app.refresh_cards()
        started = threading.Event()
        release = threading.Event()
        calls = []

        def lookup(name):
            calls.append(name)
            if name == "Island":
                started.set()
                if not release.wait(5):
                    raise TimeoutError("Test did not release first lookup")
                raise ValueError("Stale failure")
            return Image.new("RGB", (200, 320), "blue"), {"released_at": "2016-01-01"}

        self.app.client.card_image = lookup
        self.app.card_list.selection_set(0)
        self.app.card_selected()
        self.assertTrue(started.wait(2))
        self.app.card_list.selection_clear(0, "end")
        self.app.card_list.selection_set(1)
        self.app.card_selected()
        with patch("app.messagebox.showerror") as error, self.assertLogs(level="ERROR"):
            self.wait_for(lambda: self.app.loaded_card == "Plains")
            release.set()
            self.wait_for(lambda: len(calls) == 2 and not self.app.results.empty())
            self.app.update()
        error.assert_not_called()
        self.assertEqual(calls, ["Island", "Plains"])
        self.assertEqual(self.app.variant_list.size(), 1)
        self.assertEqual(str(self.app.export_button["state"]), "normal")

    def test_failed_load_can_retry(self):
        self.db.save_deck("Deck", "Blue", 1, "#ff0000", {"Island": 1})
        self.app.refresh_cards()
        result = (Image.new("RGB", (200, 320), "blue"), {"released_at": "2016-01-01"})
        with patch.object(self.app.client, "card_image", side_effect=[ValueError("offline"), result]), \
                patch("app.messagebox.showerror") as error, self.assertLogs(level="ERROR"):
            notebook = next(widget for widget in self.app.winfo_children() if widget.winfo_class() == "TNotebook")
            notebook.select(1)
            self.app.update()
            self.app.card_list.selection_set(0)
            self.app.card_list.event_generate("<<ListboxSelect>>")
            self.wait_for(lambda: str(self.app.retry_button["state"]) == "normal")
            error.assert_called_once()
            self.assertEqual(str(self.app.retry_button["state"]), "normal")
            self.app.retry_button.invoke()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual(str(self.app.retry_button["state"]), "disabled")

    def test_refresh_reloads_selected_card_with_new_memberships(self):
        deck_id = self.db.save_deck("Deck", "Blue", 1, "#ff0000", {"Island": 1})
        self.app.refresh_cards()
        result = (Image.new("RGB", (200, 320), "blue"), {"released_at": "2016-01-01"})
        with patch.object(self.app.client, "card_image", return_value=result):
            self.app.card_list.selection_set(0)
            self.app.card_selected()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.db.save_deck("Deck", "Blue", 1, "#ff0000", {"Island": 3}, deck_id)
            self.app.refresh_cards()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual(self.app.variants[0][1], 3)

    def test_deck_specific_groups_and_printing_selection(self):
        first = self.db.save_deck("Hats", "Blue", 1, "#ff0000", {"Island": 2})
        self.db.save_deck("Other", "Blue", 33, "#0000ff", {"Island": 1})
        self.app.refresh_cards()
        printing_id = "d1f19487-faf8-4ea6-9cbf-668c156d69b6"
        image = Image.new("RGB", (200, 320), "#cccccc")
        printing = {"id": printing_id, "name": "Island", "released_at": "2016-01-01",
                    "set_name": "Test", "set": "tst", "collector_number": "1", "lang": "en",
                    "games": ["paper"], "image_uris": {"normal": "https://cards.scryfall.io/test"}}
        with patch.object(self.app.client, "card_image", return_value=(image, printing)), \
                patch.object(self.app.client, "printings", return_value=[printing]):
            self.app.card_list.selection_set(0)
            self.app.card_selected()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual(len(self.app.groups), 1)
            self.app._save_printing(printing_id)
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual(self.db.shared_printing("Island"), printing_id)
            self.app.unique_deck.current(0)
            self.app.unique_deck_changed()
            self.app.unique_flag.set(True)
            self.app.set_unique()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual([g[0] for g in self.app.groups], ["Shared copies", "Deck only: Hats"])
            self.app.group_selector.current(1)
            self.app.group_changed()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual(self.app.variants[0][1], 2)
            self.assertEqual([m.deck.name for m in self.app.variants[0][2]], ["Hats"])
            self.app.choose_printing()
            self.wait_for(lambda: any(isinstance(w, tk.Toplevel) for w in self.app.winfo_children()))
            dialog = next(w for w in self.app.winfo_children() if isinstance(w, tk.Toplevel))
            listing = next(w for w in dialog.winfo_children() if isinstance(w, tk.Listbox))
            listing.selection_set(0)
            button = next(w for w in dialog.winfo_children() if w.winfo_class() == "TButton")
            button.invoke()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual(self.db.memberships("Island")[0].printing_id, printing_id)
            self.assertEqual(self.app.groups[1][2], printing_id)
            export_dir = Path(self.temp.name) / "exports"
            export_dir.mkdir()
            with patch("app.filedialog.askdirectory", return_value=str(export_dir)), \
                    patch("app.messagebox.showinfo"):
                self.app.export_images()
                self.wait_for(lambda: not self.app.busy)
            exported = sorted(export_dir.glob("*.png"))
            self.assertEqual(len(exported), 2)
            self.assertIn("Deck only", exported[0].name)
            with Image.open(exported[0]) as rendered:
                from visualization import mark_coordinates
                left_y = mark_coordinates(1, 200, 320)[1]
                right_y = mark_coordinates(33, 200, 320)[1]
                self.assertEqual(rendered.getpixel((0, left_y)), (255, 0, 0))
                self.assertEqual(rendered.getpixel((199, right_y)), (204, 204, 204))
            self.app.reset_printing()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertIsNone(self.db.memberships("Island")[0].printing_id)
        self.assertTrue(self.db.memberships("Island")[0].unique_printing)

    def test_retry_keeps_specific_group(self):
        deck_id = self.db.save_deck("Hats", "Blue", 1, "#ff0000", {"Island": 1})
        self.db.save_deck("Other", "Blue", 33, "#0000ff", {"Island": 1})
        self.db.set_deck_printing("Island", deck_id, True, None)
        self.app.refresh_cards()
        result = (Image.new("RGB", (200, 320), "blue"), {"released_at": "2016-01-01"})
        with patch.object(self.app.client, "card_image", side_effect=[result, ValueError("offline"), result]), \
                patch("app.messagebox.showerror"), self.assertLogs(level="ERROR"):
            self.app.card_list.selection_set(0)
            self.app.card_selected()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.app.group_selector.current(1)
            self.app.group_changed()
            self.wait_for(lambda: str(self.app.retry_button["state"]) == "normal")
            self.app.retry_button.invoke()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual(self.app.group_selector.get(), "Deck only: Hats")
            self.assertEqual([m.deck.name for m in self.app.variants[0][2]], ["Hats"])

    def test_pool_by_deck_filter_shows_shared_group_and_updates(self):
        first = self.db.save_deck("New", "Blue", 1, "#ff0000",
                                  {"Island": 2, "Shared": 1, "Plains": 1})
        second = self.db.save_deck("Other", "Red", 33, "#0000ff",
                                   {"Island": 1, "Shared": 1, "Forest": 1})
        self.db.save_deck("Third", "Green", 34, "#00ff00", {"Island": 1})
        self.db.set_deck_printing("Island", first, True, None)
        self.app.refresh_decks()
        self.app.card_filter.set("Pool by deck")
        self.app.update()
        self.assertEqual(str(self.app.deck_selector["state"]), "readonly")
        self.assertEqual(self.app.card_rows, [])
        self.app.card_deck.set("New")
        self.assertEqual([c.name for c in self.app.card_rows], ["Shared"])
        self.app.card_deck.set("Other")
        self.assertEqual([c.name for c in self.app.card_rows], ["Island", "Shared"])
        result = (Image.new("RGB", (200, 320), "#cccccc"), {"released_at": "2016-01-01"})
        with patch.object(self.app.client, "card_image", return_value=result):
            self.app.card_list.selection_set(0)
            self.app.card_selected()
            self.wait_for(lambda: self.app.loaded_card == "Island")
            self.assertEqual(self.app.group_selector.get(), "Shared copies")
            self.assertEqual(self.app.unique_deck.get(), "Other")
            self.assertEqual({m.deck.name for m in self.app.variants[0][2]}, {"Other", "Third"})
            self.app.card_search.set("shared")
            self.assertEqual([c.name for c in self.app.card_rows], ["Shared"])
            self.app.card_search.set("")
            self.db.save_deck("Other", "Red", 33, "#0000ff", {"Forest": 1}, second)
            self.app.refresh_cards()
            self.assertEqual(self.app.card_rows, [])
        self.app.card_filter.set("Pool")
        self.assertEqual(str(self.app.deck_selector["state"]), "disabled")
        self.assertEqual(self.app.card_rows, [])


if __name__ == "__main__":
    unittest.main()
