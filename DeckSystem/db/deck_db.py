"""SQLite persistence for decks and their card quantities."""

import re
import sqlite3
import sys
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def default_database_path():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "db" / "deck.db"
    return Path(__file__).resolve().parent / "deck.db"


DATABASE_PATH = default_database_path()


def name_key(name):
    return unicodedata.normalize("NFKC", " ".join(name.split())).casefold()


def clean_name(name):
    return " ".join(name.split())


@dataclass(frozen=True)
class Deck:
    deck_id: int
    name: str
    color: str
    position: int
    mark_color: str


@dataclass(frozen=True)
class Membership:
    deck: Deck
    quantity: int
    unique_printing: bool = False
    printing_id: Optional[str] = None


@dataclass(frozen=True)
class CardSummary:
    name: str
    in_pool: bool
    deck_count: int


@dataclass(frozen=True)
class SystemStats:
    deck_count: int
    deck_cards: int
    physical_cards: int
    cards_saved: int


def validate_metadata(name, color, position, mark_color):
    name, color = clean_name(name), clean_name(color)
    if not name or not color:
        raise ValueError("Deck name and deck color are required.")
    if not isinstance(position, int) or not 1 <= position <= 64:
        raise ValueError("Slot must be between 1 and 64.")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", mark_color):
        raise ValueError("Mark color must be a six-digit hex color, such as #ff0000.")
    return name, color, mark_color.lower()


class DeckDatabase:
    def __init__(self, path=DATABASE_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""CREATE TABLE IF NOT EXISTS decks (
                deck_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, color TEXT NOT NULL,
                position INTEGER NOT NULL UNIQUE)""")
            connection.execute("""CREATE TABLE IF NOT EXISTS cards (
                card_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, in_pool BOOLEAN NOT NULL DEFAULT FALSE)""")
            connection.execute("""CREATE TABLE IF NOT EXISTS deck_cards (
                deck_id INTEGER NOT NULL, card_id INTEGER NOT NULL,
                PRIMARY KEY (deck_id, card_id),
                FOREIGN KEY (deck_id) REFERENCES decks(deck_id),
                FOREIGN KEY (card_id) REFERENCES cards(card_id))""")
            self._add_column(connection, "decks", "name_key", "TEXT")
            self._add_column(connection, "decks", "mark_color", "TEXT NOT NULL DEFAULT '#000000'")
            self._add_column(connection, "cards", "name_key", "TEXT")
            self._add_column(connection, "cards", "printing_id", "TEXT")
            self._add_column(connection, "deck_cards", "quantity", "INTEGER NOT NULL DEFAULT 1")
            self._add_column(connection, "deck_cards", "unique_printing", "INTEGER NOT NULL DEFAULT 0")
            self._add_column(connection, "deck_cards", "printing_id", "TEXT")
            for row in connection.execute("SELECT name, color, position, mark_color FROM decks"):
                try:
                    validate_metadata(row["name"], row["color"], row["position"], row["mark_color"])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Existing deck {row['name']!r} has invalid metadata; correct it before migration.") from exc
            for table, id_column in (("decks", "deck_id"), ("cards", "card_id")):
                for row in connection.execute(f"SELECT {id_column}, name FROM {table}").fetchall():
                    if not name_key(row["name"]):
                        raise ValueError(f"Existing {table} contains an empty name; correct it before migration.")
                    connection.execute(f"UPDATE {table} SET name_key = ? WHERE {id_column} = ?",
                                       (name_key(row["name"]), row[id_column]))
            if connection.execute("SELECT 1 FROM deck_cards WHERE typeof(quantity) != 'integer' OR quantity < 1 LIMIT 1").fetchone():
                raise ValueError("Existing card quantities must be positive; correct them before migration.")
            if connection.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Existing database contains broken card or deck references; correct them before migration.")
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS deck_name_key ON decks(name_key)")
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS card_name_key ON cards(name_key)")
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS deck_position_unique ON decks(position)")
            for action in ("INSERT", "UPDATE"):
                connection.execute(f"""CREATE TRIGGER IF NOT EXISTS validate_deck_{action.lower()}
                    BEFORE {action} ON decks
                    WHEN NEW.position NOT BETWEEN 1 AND 64 OR NEW.position IS NULL
                         OR NEW.name_key IS NULL OR NEW.name_key = ''
                         OR NEW.mark_color IS NULL OR LENGTH(NEW.mark_color) != 7
                    BEGIN SELECT RAISE(ABORT, 'Invalid deck metadata'); END""")
                connection.execute(f"""CREATE TRIGGER IF NOT EXISTS validate_quantity_{action.lower()}
                    BEFORE {action} ON deck_cards
                    WHEN NEW.quantity IS NULL OR typeof(NEW.quantity) != 'integer' OR NEW.quantity < 1
                    BEGIN SELECT RAISE(ABORT, 'Invalid card quantity'); END""")
            connection.commit()
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise ValueError("Existing deck or card names or deck slots conflict; correct duplicates before migration.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _add_column(connection, table, column, definition):
        columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
        if column not in columns:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def decks(self, search=""):
        with closing(self.connect()) as connection, connection:
            rows = connection.execute("SELECT * FROM decks ORDER BY name COLLATE NOCASE").fetchall()
        needle = name_key(search)
        return [self._deck(row) for row in rows
                if needle in name_key(row["name"]) or needle in name_key(row["color"])]

    def statistics(self):
        with closing(self.connect()) as connection:
            connection.execute("BEGIN")
            deck_count = connection.execute("SELECT COUNT(*) FROM decks").fetchone()[0]
            rows = connection.execute(
                "SELECT card_id, quantity, unique_printing FROM deck_cards").fetchall()

        deck_cards = 0
        separate_cards = 0
        shared_maxima = {}
        for row in rows:
            quantity = row["quantity"]
            deck_cards += quantity
            if row["unique_printing"]:
                separate_cards += quantity
            else:
                card_id = row["card_id"]
                shared_maxima[card_id] = max(shared_maxima.get(card_id, 0), quantity)
        physical_cards = separate_cards + sum(shared_maxima.values())
        return SystemStats(deck_count, deck_cards, physical_cards, deck_cards - physical_cards)

    @staticmethod
    def _deck(row):
        return Deck(row["deck_id"], row["name"], row["color"], row["position"], row["mark_color"])

    def save_deck(self, name, color, position, mark_color, cards=None, deck_id=None):
        name, color, mark_color = validate_metadata(name, color, position, mark_color)
        if cards is not None:
            if not cards:
                raise ValueError("A deck list must contain at least one card.")
            for card_name, quantity in cards.items():
                if (not clean_name(card_name) or not isinstance(quantity, int) or isinstance(quantity, bool)
                        or not 1 <= quantity <= 9223372036854775807):
                    raise ValueError("Card names and positive whole-number quantities are required.")
            if len({name_key(card_name) for card_name in cards}) != len(cards):
                raise ValueError("Duplicate card names must be combined before saving.")
        if deck_id is None and cards is None:
            raise ValueError("Select a card list to create a deck.")
        try:
            with closing(self.connect()) as connection, connection:
                if deck_id is None:
                    cursor = connection.execute(
                        "INSERT INTO decks(name, name_key, color, position, mark_color) VALUES (?, ?, ?, ?, ?)",
                        (name, name_key(name), color, position, mark_color))
                    deck_id = cursor.lastrowid
                else:
                    cursor = connection.execute(
                        "UPDATE decks SET name=?, name_key=?, color=?, position=?, mark_color=? WHERE deck_id=?",
                        (name, name_key(name), color, position, mark_color, deck_id))
                    if cursor.rowcount != 1:
                        raise ValueError("The selected deck no longer exists.")
                if cards is not None:
                    old_cards = {row["name_key"]: (row["unique_printing"], row["printing_id"])
                                 for row in connection.execute("""SELECT cards.name_key, deck_cards.unique_printing,
                                     deck_cards.printing_id FROM deck_cards JOIN cards USING(card_id)
                                     WHERE deck_id=?""", (deck_id,))}
                    connection.execute("DELETE FROM deck_cards WHERE deck_id=?", (deck_id,))
                    for card_name, quantity in cards.items():
                        card_name = clean_name(card_name)
                        connection.execute("INSERT OR IGNORE INTO cards(name, name_key) VALUES (?, ?)",
                                           (card_name, name_key(card_name)))
                        card_id = connection.execute("SELECT card_id FROM cards WHERE name_key=?",
                                                     (name_key(card_name),)).fetchone()[0]
                        unique, printing = old_cards.get(name_key(card_name), (0, None))
                        connection.execute("""INSERT INTO deck_cards
                            (deck_id, card_id, quantity, unique_printing, printing_id) VALUES (?, ?, ?, ?, ?)""",
                                           (deck_id, card_id, quantity, unique, printing))
            return deck_id
        except sqlite3.IntegrityError as exc:
            raise ValueError("Deck name or slot is already in use, or the deck data is invalid.") from exc

    def delete_deck(self, deck_id):
        with closing(self.connect()) as connection, connection:
            connection.execute("DELETE FROM deck_cards WHERE deck_id=?", (deck_id,))
            cursor = connection.execute("DELETE FROM decks WHERE deck_id=?", (deck_id,))
            if cursor.rowcount != 1:
                raise ValueError("The selected deck no longer exists.")

    def deck_cards(self, deck_id):
        with closing(self.connect()) as connection, connection:
            rows = connection.execute("""SELECT cards.name, deck_cards.quantity FROM deck_cards
                JOIN cards USING(card_id) WHERE deck_id=? ORDER BY cards.name COLLATE NOCASE""",
                                      (deck_id,)).fetchall()
        return [(row["name"], row["quantity"]) for row in rows]

    def cards(self, search=""):
        with closing(self.connect()) as connection, connection:
            rows = connection.execute("""SELECT DISTINCT cards.name FROM cards
                JOIN deck_cards USING(card_id) ORDER BY cards.name COLLATE NOCASE""").fetchall()
        needle = name_key(search)
        return [row["name"] for row in rows if needle in name_key(row["name"])]

    def card_summaries(self, search="", in_pool=None, deck_id=None):
        if in_pool is not None and not isinstance(in_pool, bool):
            raise ValueError("Pool filter must be true, false, or unspecified.")
        with closing(self.connect()) as connection, connection:
            rows = connection.execute("""SELECT cards.name, COUNT(*) AS deck_count,
                SUM(CASE WHEN deck_cards.unique_printing = 0 THEN 1 ELSE 0 END) AS shared_count,
                MAX(CASE WHEN deck_cards.deck_id = ? AND deck_cards.unique_printing = 1 THEN 1 ELSE 0 END) AS selected_unique,
                MAX(CASE WHEN deck_cards.deck_id = ? AND deck_cards.unique_printing = 0 THEN 1 ELSE 0 END) AS selected_shared
                FROM cards JOIN deck_cards USING(card_id)
                WHERE (? IS NULL OR EXISTS (
                    SELECT 1 FROM deck_cards AS selected
                    WHERE selected.card_id = cards.card_id AND selected.deck_id = ?
                ))
                GROUP BY cards.card_id""",
                (deck_id, deck_id, deck_id, deck_id)).fetchall()
        needle = name_key(search)
        cards = [CardSummary(row["name"], row["shared_count"] >= 2, row["deck_count"]) for row in rows
                 if needle in name_key(row["name"])
                 and (in_pool is None or (in_pool and row["shared_count"] >= 2
                                           and (deck_id is None or row["selected_shared"]))
                      or (not in_pool and (row["selected_unique"] or row["shared_count"] < 2)))]
        return sorted(cards, key=lambda card: (-card.deck_count, name_key(card.name), card.name))

    def memberships(self, card_name):
        with closing(self.connect()) as connection, connection:
            rows = connection.execute("""SELECT decks.*, deck_cards.quantity,
                deck_cards.unique_printing, deck_cards.printing_id FROM deck_cards
                JOIN cards USING(card_id) JOIN decks USING(deck_id)
                WHERE cards.name_key=? ORDER BY decks.position""", (name_key(card_name),)).fetchall()
        return [Membership(self._deck(row), row["quantity"], bool(row["unique_printing"]), row["printing_id"]) for row in rows]

    def shared_printing(self, card_name):
        with closing(self.connect()) as connection:
            row = connection.execute("SELECT printing_id FROM cards WHERE name_key=?", (name_key(card_name),)).fetchone()
        if row is None:
            raise ValueError("Card no longer exists.")
        return row["printing_id"]

    def set_shared_printing(self, card_name, printing_id):
        with closing(self.connect()) as connection, connection:
            cursor = connection.execute("UPDATE cards SET printing_id=? WHERE name_key=?", (printing_id, name_key(card_name)))
            if cursor.rowcount != 1:
                raise ValueError("Card no longer exists.")

    def set_deck_printing(self, card_name, deck_id, unique, printing_id):
        if not isinstance(unique, bool):
            raise ValueError("Unique status must be true or false.")
        with closing(self.connect()) as connection, connection:
            cursor = connection.execute("""UPDATE deck_cards SET unique_printing=?, printing_id=?
                WHERE deck_id=? AND card_id=(SELECT card_id FROM cards WHERE name_key=?)""",
                (int(unique), printing_id if unique else None, deck_id, name_key(card_name)))
            if cursor.rowcount != 1:
                raise ValueError("This card is no longer in the selected deck.")
