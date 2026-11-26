from db.db_manager import CardDB

db = CardDB()
cursor = db.cursor

print("challenge_slots schema:")
schema = cursor.execute("PRAGMA table_info(challenge_slots)").fetchall()
for row in schema:
    print(f"  {row[1]}: {row[2]}")

print("\ngame_records schema:")
schema = cursor.execute("PRAGMA table_info(game_records)").fetchall()
for row in schema:
    print(f"  {row[1]}: {row[2]}")

db.close()
