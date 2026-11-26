"""Parse deck lists without changing the database."""

import csv
import io
import re
from pathlib import Path

from db.deck_db import clean_name, name_key


class ImportErrorDetails(ValueError):
    pass


def parse_deck(path):
    path = Path(path)
    if path.suffix.casefold() not in (".txt", ".csv"):
        raise ImportErrorDetails("Choose a .txt or .csv file.")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeError as exc:
        raise ImportErrorDetails("The file must be UTF-8 encoded.") from exc
    return parse_csv(text) if path.suffix.casefold() == ".csv" else parse_text(text)


def _collect(rows):
    cards = {}
    keys = {}
    errors = []
    for line, quantity_text, name in rows:
        name = clean_name(name)
        quantity_text = quantity_text.strip()
        if (not re.fullmatch(r"[0-9]+", quantity_text) or len(quantity_text) > 19
                or int(quantity_text) < 1 or int(quantity_text) > 9223372036854775807 or not name):
            errors.append(f"Line {line}: expected a positive integer quantity within the SQLite range and a card name.")
            continue
        key = name_key(name)
        if key not in keys:
            keys[key] = name
            cards[name] = 0
        cards[keys[key]] += int(quantity_text)
        if cards[keys[key]] > 9223372036854775807:
            errors.append(f"Line {line}: combined quantity exceeds the SQLite range.")
    if errors:
        raise ImportErrorDetails("\n".join(errors))
    if not cards:
        raise ImportErrorDetails("The file does not contain any cards.")
    return cards


def parse_text(text):
    rows = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        match = re.fullmatch(r"\s*(\d+)\s+(?:-\s*)?(.+?)\s*", line)
        rows.append((line_number, match.group(1), match.group(2)) if match
                    else (line_number, "", ""))
    return _collect(rows)


def parse_csv(text):
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    rows = []
    errors = []
    first = True
    order = (0, 1)
    try:
        for row in reader:
            line = reader.line_num
            if not row or all(not cell.strip() for cell in row):
                continue
            if len(row) != 2:
                errors.append(f"Line {line}: expected exactly two CSV columns.")
                continue
            if first:
                first = False
                headings = [cell.strip().casefold() for cell in row]
                quantities = {"quantity", "qty"}
                names = {"card name", "name", "card"}
                if headings[0] in quantities and headings[1] in names:
                    continue
                if headings[1] in quantities and headings[0] in names:
                    order = (1, 0)
                    continue
            rows.append((line, row[order[0]], row[order[1]]))
    except csv.Error as exc:
        raise ImportErrorDetails(f"Line {reader.line_num}: invalid CSV: {exc}") from exc
    if errors:
        raise ImportErrorDetails("\n".join(errors))
    return _collect(rows)
