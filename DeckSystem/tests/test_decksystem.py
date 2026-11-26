import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from db.deck_db import Deck, DeckDatabase, Membership, SystemStats, default_database_path
from deck_import import ImportErrorDetails, parse_csv, parse_deck, parse_text
from visualization import (CardLookupError, ScryfallClient, choose_printing,
                           copy_variants, export_copies, mark_coordinates, render_card)


class ImportTests(unittest.TestCase):
    def test_text_formats_and_duplicate_names(self):
        self.assertEqual(parse_text("1 - Adarkar Wastes\n1 adarkar wastes\n3 Island\n2 Island\n"),
                         {"Adarkar Wastes": 2, "Island": 5})

    def test_csv_headers_order_and_quoted_commas(self):
        self.assertEqual(parse_csv('card name,qty\n"Hugh, First of Many",1\nIsland,3\n'),
                         {"Hugh, First of Many": 1, "Island": 3})
        self.assertEqual(parse_csv('1,"Hugh, First of Many"\n'), {"Hugh, First of Many": 1})

    def test_invalid_rows_report_line(self):
        for text in ("0 Island", "Island", "2 "):
            with self.subTest(text=text), self.assertRaisesRegex(ImportErrorDetails, "Line 1"):
                parse_text(text)
        with self.assertRaisesRegex(ImportErrorDetails, "Line 2"):
            parse_csv("1,Island\n1,Hugh, First of Many\n")

    def test_read_bom(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "deck.txt"
            path.write_text("1 Võx, Child of the Collective", encoding="utf-8-sig")
            self.assertEqual(parse_deck(path), {"Võx, Child of the Collective": 1})


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "deck.db"
        self.db = DeckDatabase(self.path)

    def test_statistics_counts_quantities_shared_and_separate_copies(self):
        self.assertEqual(self.db.statistics(), SystemStats(0, 0, 0, 0))
        first = self.db.save_deck("Alpha", "Blue", 1, "#ff0000", {"Island": 4, "Plains": 2})
        second = self.db.save_deck("Beta", "Blue", 2, "#ff0000", {"island": 2, "Plains": 1})
        third = self.db.save_deck("Gamma", "Blue", 3, "#ff0000", {"Island": 3})
        self.assertEqual(self.db.statistics(), SystemStats(3, 12, 6, 6))
        self.db.set_deck_printing("Island", third, True, None)
        self.assertEqual(self.db.statistics(), SystemStats(3, 12, 9, 3))
        self.db.set_deck_printing("Island", first, True, None)
        self.db.set_deck_printing("Island", second, True, None)
        self.assertEqual(self.db.statistics(), SystemStats(3, 12, 11, 1))
        self.db.save_deck("Beta", "Blue", 2, "#ff0000", {"Forest": 1}, second)
        self.assertEqual(self.db.statistics(), SystemStats(3, 10, 10, 0))
        self.db.delete_deck(first)
        self.assertEqual(self.db.statistics(), SystemStats(2, 4, 4, 0))
        self.db.delete_deck(second)
        self.db.delete_deck(third)
        self.assertEqual(self.db.statistics(), SystemStats(0, 0, 0, 0))

    def test_database_location_for_source_and_frozen_application(self):
        source_path = default_database_path()
        self.assertEqual(source_path.name, "deck.db")
        self.assertEqual(source_path.parent.name, "db")
        with patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "executable", str(Path(self.temp.name) / "DeckSystem.exe")):
            self.assertEqual(default_database_path(), Path(self.temp.name) / "db" / "deck.db")
        self.assertEqual(default_database_path(), source_path)

    def test_save_search_replace_and_delete(self):
        first = self.db.save_deck("Alpha", "Blue", 1, "#ff00ff", {"Island": 12, "Hugh, First of Many": 1})
        second = self.db.save_deck("Beta", "Green", 64, "#000000", {"island": 8})
        self.assertEqual([d.name for d in self.db.decks("BLUE")], ["Alpha"])
        self.assertEqual(self.db.cards("ISL"), ["Island"])
        self.assertEqual([m.quantity for m in self.db.memberships("ISLAND")], [12, 8])
        self.db.save_deck("Alpha", "Red", 32, "#123456", {"Plains": 3}, first)
        self.assertEqual(self.db.deck_cards(first), [("Plains", 3)])
        self.assertEqual([m.quantity for m in self.db.memberships("Island")], [8])
        self.db.delete_deck(second)
        self.assertEqual(self.db.cards(), ["Plains"])
        self.assertEqual(DeckDatabase(self.path).deck_cards(first), [("Plains", 3)])

    def test_conflicts_do_not_replace_existing_deck(self):
        deck_id = self.db.save_deck("Alpha", "Blue", 1, "#000000", {"Island": 2})
        self.db.save_deck("Beta", "Black", 2, "#ffffff", {"Swamp": 1})
        for name, position in (("beta", 3), ("Gamma", 2)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.db.save_deck(name, "Red", position, "#abcdef", {"Plains": 1}, deck_id)
        self.assertEqual(self.db.deck_cards(deck_id), [("Island", 2)])

    def test_pool_and_deck_filters_order_persist_and_refresh(self):
        first = self.db.save_deck("Alpha", "Blue", 1, "#ff0000",
                                  {"Island": 12, "Shared": 1, "Plains": 2})
        second = self.db.save_deck("Beta", "Green", 64, "#000000",
                                   {"island": 8, "Shared": 1, "Forest": 1})
        third = self.db.save_deck("Gamma", "Green", 63, "#123456", {"Island": 1})
        self.assertEqual([(c.name, c.deck_count) for c in self.db.card_summaries()],
                         [("Island", 3), ("Shared", 2), ("Forest", 1), ("Plains", 1)])
        reopened = DeckDatabase(self.path)
        self.assertEqual([c.name for c in reopened.card_summaries(in_pool=True)], ["Island", "Shared"])
        self.assertEqual([c.name for c in reopened.card_summaries(in_pool=False, deck_id=first)], ["Plains"])
        self.assertEqual([c.name for c in reopened.card_summaries(in_pool=False, deck_id=second)], ["Forest"])
        self.assertEqual(reopened.card_summaries("is", True)[0].deck_count, 3)
        self.db.delete_deck(third)
        self.assertEqual(self.db.card_summaries(in_pool=True)[0].deck_count, 2)
        self.db.save_deck("Beta", "Green", 64, "#000000", {"Forest": 1}, second)
        self.assertEqual(self.db.card_summaries(in_pool=True), [])
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=False, deck_id=first)],
                         ["Island", "Plains", "Shared"])
        self.db.save_deck("Alpha", "Blue", 1, "#ff0000", {"Island": 2}, first)
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=False, deck_id=first)], ["Island"])

    def test_specific_printing_survives_replace_and_unique_is_excluded_from_pool(self):
        first = self.db.save_deck("Alpha", "Blue", 1, "#ff0000", {"Island": 12, "Shared": 1})
        second = self.db.save_deck("Beta", "Green", 64, "#000000", {"Island": 8})
        third = self.db.save_deck("Gamma", "Green", 63, "#123456", {"Island": 3})
        self.db.set_shared_printing("Island", "shared-id")
        self.db.set_deck_printing("Island", first, True, "exclusive-id")
        memberships = self.db.memberships("Island")
        self.assertEqual([(m.deck.name, m.unique_printing, m.printing_id) for m in memberships],
                         [("Alpha", True, "exclusive-id"), ("Gamma", False, None), ("Beta", False, None)])
        self.assertEqual(self.db.shared_printing("island"), "shared-id")
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=True)], ["Island"])
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=False, deck_id=first)],
                         ["Island", "Shared"])
        self.assertEqual(self.db.card_summaries(in_pool=False, deck_id=second), [])
        self.db.save_deck("Alpha", "Blue", 1, "#ff0000", {"Island": 4}, first)
        reopened = DeckDatabase(self.path)
        self.assertEqual(reopened.shared_printing("Island"), "shared-id")
        self.assertEqual(reopened.memberships("Island")[0].printing_id, "exclusive-id")
        self.assertEqual(reopened.memberships("Island")[0].quantity, 4)
        self.db.delete_deck(third)
        self.assertEqual(self.db.card_summaries(in_pool=True), [])
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=False, deck_id=second)], ["Island"])
        self.db.set_deck_printing("Island", first, False, None)
        self.assertEqual(self.db.memberships("Island")[0].printing_id, None)
        self.assertEqual(len(self.db.card_summaries(in_pool=True)), 1)

    def test_pool_for_selected_deck_requires_shared_membership(self):
        first = self.db.save_deck("Alpha", "Blue", 1, "#ff0000",
                                  {"Island": 12, "Shared": 1, "Plains": 1})
        second = self.db.save_deck("Beta", "Green", 2, "#00ff00",
                                   {"Island": 8, "Shared": 1, "Forest": 1})
        third = self.db.save_deck("Gamma", "Red", 3, "#ff0000",
                                  {"Island": 1, "Mountain": 1})
        self.assertEqual([(c.name, c.deck_count) for c in self.db.card_summaries(in_pool=True, deck_id=first)],
                         [("Island", 3), ("Shared", 2)])
        self.assertEqual([c.name for c in self.db.card_summaries("sh", True, second)], ["Shared"])
        self.db.set_deck_printing("Island", first, True, None)
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=True, deck_id=first)], ["Shared"])
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=True, deck_id=third)], ["Island"])
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=True)], ["Island", "Shared"])
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=False, deck_id=first)],
                         ["Island", "Plains"])
        self.db.delete_deck(third)
        self.assertEqual([c.name for c in self.db.card_summaries(in_pool=True, deck_id=second)], ["Shared"])

    def test_migration_preserves_legacy_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy.db"
            with closing(sqlite3.connect(path)) as con, con:
                con.executescript("""
                    CREATE TABLE decks(deck_id INTEGER PRIMARY KEY, name TEXT NOT NULL, color TEXT NOT NULL, position INTEGER NOT NULL UNIQUE);
                    CREATE TABLE cards(card_id INTEGER PRIMARY KEY, name TEXT NOT NULL, in_pool BOOLEAN NOT NULL DEFAULT FALSE);
                    CREATE TABLE deck_cards(deck_id INTEGER NOT NULL, card_id INTEGER NOT NULL, PRIMARY KEY(deck_id, card_id));
                    INSERT INTO decks VALUES(1, 'Legacy', 'Blue', 1);
                    INSERT INTO cards VALUES(1, 'Island', 0);
                    INSERT INTO deck_cards VALUES(1, 1);
                """)
            db = DeckDatabase(path)
            self.assertEqual(db.deck_cards(1), [("Island", 1)])
            self.assertEqual(db.decks()[0].mark_color, "#000000")

    def test_migration_rolls_back_on_duplicate_names(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy.db"
            with closing(sqlite3.connect(path)) as con, con:
                con.executescript("""
                    CREATE TABLE decks(deck_id INTEGER PRIMARY KEY, name TEXT NOT NULL, color TEXT NOT NULL, position INTEGER NOT NULL UNIQUE);
                    INSERT INTO decks VALUES(1, 'Alpha', 'Blue', 1);
                    INSERT INTO decks VALUES(2, 'alpha', 'Red', 2);
                """)
            with self.assertRaisesRegex(ValueError, "conflict"):
                DeckDatabase(path)
            with closing(sqlite3.connect(path)) as con, con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM decks").fetchone()[0], 2)
                self.assertNotIn("name_key", [r[1] for r in con.execute("PRAGMA table_info(decks)")])


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.one = Membership(Deck(1, "One", "Blue", 1, "#ff0000"), 12)
        self.two = Membership(Deck(2, "Two", "Red", 64, "#ffffff"), 8)

    def test_copy_variants_and_all_edge_slots(self):
        variants = copy_variants([self.one, self.two])
        self.assertEqual([(v[0], v[1], len(v[2])) for v in variants], [(1, 8, 2), (9, 4, 1)])
        coords = [mark_coordinates(position, 200, 320) for position in range(1, 65)]
        self.assertEqual(len(set(coords)), 64)
        self.assertEqual(coords[0][1], 36)
        self.assertEqual(coords[31][1], 284)
        self.assertEqual(coords[0][0], 0)
        self.assertEqual(coords[32][2], 199)

    def test_render_preserves_card_and_white_mark_visible(self):
        image = Image.new("RGB", (200, 320), "#123456")
        rendered = render_card(image, [self.one, self.two])
        self.assertEqual(rendered.size, image.size)
        self.assertEqual(rendered.crop((9, 0, 191, 320)).tobytes(),
                         image.crop((9, 0, 191, 320)).tobytes())
        self.assertEqual(rendered.getpixel((0, 36)), (255, 0, 0))
        y = mark_coordinates(64, 200, 320)[1]
        self.assertEqual(rendered.getpixel((199, y)), (255, 255, 255))
        self.assertIn((0, 0, 0), [rendered.getpixel((199, y + offset)) for offset in range(-3, 4)])

    def test_marks_touch_both_edges_across_all_slots(self):
        image = Image.new("RGB", (200, 320), "#123456")
        for position in range(1, 65):
            member = Membership(Deck(position, "deck", "color", position, "#ff0000"), 1)
            rendered = render_card(image, [member])
            _, y, _, _ = mark_coordinates(position, 200, 320)
            x = 0 if position <= 32 else 199
            with self.subTest(position=position):
                self.assertEqual(rendered.getpixel((x, y)), (255, 0, 0))
                self.assertEqual(rendered.crop((9, 0, 191, 320)).tobytes(),
                                 image.crop((9, 0, 191, 320)).tobytes())

    def test_adjacent_marks_are_distinct_and_sized_for_preview(self):
        image = Image.new("RGB", (745, 1040), "#123456")
        for side in (0, 32):
            marks = [Membership(Deck(i, str(i), "color", i, "#ff0000"), 1)
                     for i in range(side + 1, side + 33)]
            rendered = render_card(image, marks)
            x = 0 if side == 0 else 744
            ys = [mark_coordinates(i, 745, 1040)[1] for i in range(side + 1, side + 33)]
            for y in ys:
                self.assertEqual(rendered.getpixel((x, y)), (255, 0, 0))
            for left, right in zip(ys, ys[1:]):
                self.assertEqual(rendered.getpixel((x, (left + right) // 2)), (18, 52, 86))
            preview = rendered.copy()
            preview.thumbnail((460, 570))
            self.assertGreaterEqual(round(745 * 0.045 * preview.width / 745), 18)
            preview_x = 1 if side == 0 else preview.width - 2
            red_rows = [y for y in range(preview.height)
                        if (lambda pixel: pixel[0] > 180 and pixel[0] > 2 * pixel[1])(
                            preview.getpixel((preview_x, y)))]
            groups = []
            for y in red_rows:
                if not groups or y > groups[-1][-1] + 1:
                    groups.append([y])
                else:
                    groups[-1].append(y)
            self.assertEqual(len(groups), 32)
            self.assertGreaterEqual(min(map(len, groups)), 4)

    def test_marks_follow_transparent_card_edges(self):
        image = Image.new("RGBA", (200, 320))
        y = mark_coordinates(1, 200, 320)[1]
        for x in range(4, 196):
            image.putpixel((x, y), (1, 2, 3, 255))
        left = Membership(Deck(1, "Left", "Blue", 1, "#ff0000"), 1)
        right = Membership(Deck(2, "Right", "Blue", 33, "#0000ff"), 1)
        rendered = render_card(image, [left, right])
        self.assertEqual(rendered.getpixel((3, y)), (255, 255, 255))
        self.assertEqual(rendered.getpixel((4, y)), (255, 0, 0))
        self.assertEqual(rendered.getpixel((195, y)), (0, 0, 255))
        self.assertEqual(rendered.getpixel((196, y)), (255, 255, 255))

    def test_export_every_copy_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Image.new("RGB", (200, 320), "blue")
            variants = copy_variants([self.one, self.two])
            paths = export_copies(folder, "Island", image, variants)
            self.assertEqual(len(paths), 12)
            self.assertTrue(all(path.exists() for path in paths))
            first = paths[0].read_bytes()
            with self.assertRaises(FileExistsError):
                export_copies(folder, "Island", image, variants)
            self.assertEqual(paths[0].read_bytes(), first)

    def test_printing_date_fallback_and_paper(self):
        def printing(date, ident, games=("paper",), face=False):
            result = {"released_at": date, "id": ident, "games": games}
            result["card_faces" if face else "image_uris"] = (
                [{"image_uris": {"normal": "https://cards.scryfall.io/image"}}]
                if face else {"normal": "https://cards.scryfall.io/image"})
            return result
        older = printing("2010-01-01", "z")
        recent = printing("2017-01-01", "b", face=True)
        first = printing("2016-01-01", "a")
        digital = printing("2016-01-01", "0", games=("arena",))
        placeholder = printing("2016-01-01", "00")
        placeholder["image_status"] = "placeholder"
        self.assertEqual(choose_printing([older, recent, first, digital, placeholder]), first)
        self.assertEqual(choose_printing([older, printing("2015-12-31", "c")])["id"], "c")
        with self.assertRaises(CardLookupError):
            choose_printing([digital, placeholder])

    def test_transparent_image_uses_white_background(self):
        image = Image.new("RGBA", (200, 320), (0, 0, 0, 0))
        rendered = render_card(image, [])
        self.assertEqual(rendered.getpixel((10, 0)), (255, 255, 255))

    def test_pool_marker_is_white_vertical_stripe_at_top_right(self):
        image = Image.new("RGB", (200, 320), "#123456")
        unmarked = render_card(image, [])
        marked = render_card(image, [], pool=True)
        self.assertEqual(unmarked.getpixel((199, 12)), (18, 52, 86))
        self.assertEqual(marked.getpixel((199, 12)), (255, 255, 255))
        self.assertEqual(marked.getpixel((199, 70)), (18, 52, 86))

    def test_lookup_pagination_and_image(self):
        image_bytes = io.BytesIO()
        Image.new("RGB", (40, 64), "red").save(image_bytes, format="PNG")
        named = {"prints_search_uri": "https://api.scryfall.com/search?page=1"}
        page1 = {"data": [], "has_more": True, "next_page": "https://api.scryfall.com/search?page=2"}
        printing = {"released_at": "2016-01-01", "id": "1", "games": ["paper"],
                    "image_uris": {"normal": "https://cards.scryfall.io/image"}}
        page2 = {"data": [printing], "has_more": False}
        with tempfile.TemporaryDirectory() as folder:
            client = ScryfallClient(folder)
            with patch.object(client, "_fetch", side_effect=[json.dumps(named).encode(),
                                                              json.dumps(page1).encode(),
                                                              json.dumps(page2).encode(),
                                                              image_bytes.getvalue()]) as fetch:
                image, chosen = client.card_image("Island")
            self.assertEqual(fetch.call_count, 4)
            self.assertEqual(chosen, printing)
            self.assertEqual(image.size, (40, 64))

    def test_selected_image_persists_offline_across_instances(self):
        image_bytes = io.BytesIO()
        Image.new("RGB", (40, 64), "red").save(image_bytes, format="PNG")
        printing = {"released_at": "2016-01-01", "id": "1", "games": ["paper"],
                    "image_uris": {"normal": "https://cards.scryfall.io/image"}}
        with tempfile.TemporaryDirectory() as folder:
            client = ScryfallClient(folder)
            with patch.object(client, "_fetch", side_effect=[
                json.dumps({"prints_search_uri": "https://api.scryfall.com/search"}).encode(),
                json.dumps({"data": [printing], "has_more": False}).encode(),
                image_bytes.getvalue(),
            ]):
                image, _ = client.card_image("Island")
            offline = ScryfallClient(folder)
            with patch.object(offline, "_fetch", side_effect=AssertionError("network used")):
                cached, metadata = offline.card_image("  ISLAND  ")
            self.assertEqual(image.tobytes(), cached.tobytes())
            self.assertEqual(metadata, printing)
            self.assertTrue(offline._card_cache_path("Island").exists())

    def test_specific_printings_are_cached_separately_and_validate_name(self):
        image_bytes = io.BytesIO()
        Image.new("RGB", (40, 64), "red").save(image_bytes, format="PNG")
        printing_id = "d1f19487-faf8-4ea6-9cbf-668c156d69b6"
        printing = {"name": "Island", "released_at": "2016-01-01", "id": printing_id,
                    "image_uris": {"normal": "https://cards.scryfall.io/image"}}
        with tempfile.TemporaryDirectory() as folder:
            client = ScryfallClient(folder)
            with patch.object(client, "_fetch", side_effect=[
                json.dumps(printing).encode(), json.dumps({"name": "Island"}).encode(), image_bytes.getvalue()
            ]):
                client.card_image("Island", printing_id)
            offline = ScryfallClient(folder)
            with patch.object(offline, "_fetch", side_effect=AssertionError("network used")):
                cached, metadata = offline.card_image("Island", printing_id)
            self.assertEqual(metadata["id"], printing_id)
            self.assertEqual(cached.size, (40, 64))
            self.assertNotEqual(client._card_cache_path("Island"), client._card_cache_path("Island", printing_id))
            with patch.object(client, "_json", side_effect=[printing, {"name": "Swamp"}]):
                with self.assertRaisesRegex(CardLookupError, "does not match"):
                    client.card_image("Swamp", printing_id)
            with self.assertRaisesRegex(CardLookupError, "Invalid"):
                client.card_image("Island", "invalid")

    def test_corrupt_image_cache_reports_error_without_network(self):
        with tempfile.TemporaryDirectory() as folder:
            client = ScryfallClient(folder)
            path = client._card_cache_path("Island")
            path.parent.mkdir(parents=True)
            path.write_bytes(b"bad")
            with patch.object(client, "_fetch", side_effect=AssertionError("network used")):
                with self.assertRaisesRegex(CardLookupError, "cached card image"):
                    client.card_image("Island")

    def test_bad_image_does_not_save_card_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            client = ScryfallClient(folder)
            printing = {"released_at": "2016-01-01", "id": "1", "games": ["paper"],
                        "image_uris": {"normal": "https://cards.scryfall.io/image"}}
            with patch.object(client, "_fetch", side_effect=[
                json.dumps({"prints_search_uri": "https://api.scryfall.com/search"}).encode(),
                json.dumps({"data": [printing], "has_more": False}).encode(), b"not an image",
            ]), self.assertRaises(CardLookupError):
                client.card_image("Island")
            self.assertFalse(client._card_cache_path("Island").exists())

    def test_missing_page_and_no_image_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            client = ScryfallClient(folder)
            with patch.object(client, "_json", side_effect=[
                {"prints_search_uri": "https://api.scryfall.com/search"},
                {"data": [], "has_more": True},
            ]), self.assertRaisesRegex(CardLookupError, "next printing page"):
                client.card_image("Island")


if __name__ == "__main__":
    unittest.main()
