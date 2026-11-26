"""Initialize or migrate the application database."""

from db.deck_db import DeckDatabase


if __name__ == "__main__":
    database = DeckDatabase()
    print(f"Database ready: {database.path}")
