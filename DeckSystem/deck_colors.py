"""Magic color-identity labels and deck list sort keys."""

import re

from db.deck_db import name_key


_GROUPS = (
    (0, "Colorless", ""),
    (1, "White", "W"), (1, "Blue", "U"), (1, "Black", "B"),
    (1, "Red", "R"), (1, "Green", "G"),
    (2, "Azorius", "WU"), (2, "Dimir", "UB"), (2, "Rakdos", "BR"),
    (2, "Gruul", "RG"), (2, "Selesnya", "GW"), (2, "Orzhov", "WB"),
    (2, "Izzet", "UR"), (2, "Golgari", "BG"), (2, "Boros", "RW"),
    (2, "Simic", "GU"),
    (3, "Bant", "GWU"), (3, "Esper", "WUB"), (3, "Grixis", "UBR"),
    (3, "Jund", "BRG"), (3, "Naya", "RGW"), (3, "Abzan", "WBG"),
    (3, "Jeskai", "URW"), (3, "Sultai", "BGU"), (3, "Mardu", "RWB"),
    (3, "Temur", "GUR"),
    (4, "Non-White", "UBRG"), (4, "Non-Blue", "WBRG"),
    (4, "Non-Black", "WURG"), (4, "Non-Red", "WUBG"),
    (4, "Non-Green", "WUBR"),
    (5, "Five-color", "WUBRG"),
)

COLOR_GROUPS = tuple(
    name if count <= 1 else f"{name} ({symbols})"
    for count, name, symbols in sorted(_GROUPS, key=lambda group: (group[0], name_key(group[1])))
)
_BY_NAME = {name_key(name): (count, name_key(name)) for count, name, _ in _GROUPS}
_BY_SYMBOLS = {frozenset(symbols): (count, name_key(name))
               for count, name, symbols in _GROUPS if symbols}


def color_sort_key(color):
    normalized = name_key(color)
    if normalized in _BY_NAME:
        return _BY_NAME[normalized]
    for count, name, symbols in _GROUPS:
        label = name if count <= 1 else f"{name} ({symbols})"
        if normalized == name_key(label):
            return count, name_key(name)
    if re.fullmatch(r"[wubrg]{1,5}", normalized) and len(set(normalized)) == len(normalized):
        return _BY_SYMBOLS[frozenset(normalized.upper())]
    return 6, normalized


def sort_decks(decks, column, descending=False):
    decks = sorted(decks, key=lambda deck: (name_key(deck.name), deck.name, deck.deck_id))
    if column == "name":
        key = lambda deck: name_key(deck.name)
    elif column == "color":
        key = lambda deck: color_sort_key(deck.color)
    elif column == "slot":
        key = lambda deck: (0 if deck.position > 32 else 1, (deck.position - 1) % 32 + 1)
    else:
        raise ValueError(f"Unknown deck sort column: {column}")
    return sorted(decks, key=key, reverse=descending)
