import unittest

from db.deck_db import Deck
from deck_colors import COLOR_GROUPS, color_sort_key, sort_decks


class DeckColorTests(unittest.TestCase):
    def test_all_32_color_identities_are_distinct(self):
        self.assertEqual(len(COLOR_GROUPS), 32)
        keys = [color_sort_key(label) for label in COLOR_GROUPS]
        self.assertEqual(len(set(keys)), 32)
        self.assertEqual([sum(key[0] == n for key in keys) for n in range(6)],
                         [1, 5, 10, 10, 5, 1])

    def test_names_and_color_codes_use_same_groups(self):
        for label, alias in [("Azorius (WU)", "uw"), ("Esper (WUB)", "buw"),
                             ("Non-White (UBRG)", "grub"), ("Five-color (WUBRG)", "wubrg"),
                             ("Blue", "u"), ("Black", "b")]:
            with self.subTest(label=label):
                self.assertEqual(color_sort_key(label), color_sort_key(alias))
        self.assertEqual(color_sort_key("ESPER"), color_sort_key("Esper (WUB)"))
        self.assertEqual(color_sort_key("custom"), (6, "custom"))
        self.assertEqual(color_sort_key("WW"), (6, "ww"))

    def test_sort_columns_and_stable_name_tiebreaks(self):
        decks = [
            Deck(1, "Zulu", "Esper", 1, "#000000"),
            Deck(2, "Beta", "Blue", 42, "#000000"),
            Deck(3, "Alpha", "U", 33, "#000000"),
            Deck(4, "Gamma", "Azorius", 34, "#000000"),
            Deck(5, "Custom", "Other", 2, "#000000"),
        ]
        def names(column, descending=False):
            return [deck.name for deck in sort_decks(decks, column, descending)]
        self.assertEqual(names("name"), ["Alpha", "Beta", "Custom", "Gamma", "Zulu"])
        self.assertEqual(names("name", True), ["Zulu", "Gamma", "Custom", "Beta", "Alpha"])
        self.assertEqual(names("color"), ["Alpha", "Beta", "Gamma", "Zulu", "Custom"])
        self.assertEqual(names("color", True), ["Custom", "Zulu", "Gamma", "Alpha", "Beta"])
        self.assertEqual(names("slot"), ["Alpha", "Gamma", "Beta", "Zulu", "Custom"])
        self.assertEqual(names("slot", True), ["Custom", "Zulu", "Beta", "Gamma", "Alpha"])
        with self.assertRaises(ValueError):
            sort_decks(decks, "invalid")


if __name__ == "__main__":
    unittest.main()
