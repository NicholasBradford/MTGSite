"""LAN-friendly browser interface for DeckSystem."""

import argparse
import hmac
import io
import ipaddress
import json
import logging
import os
import re
import socket
import sys
import uuid
import zipfile
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from db.deck_db import DeckDatabase
from deck_colors import COLOR_GROUPS, sort_decks
from deck_import import parse_text
from visualization import CardLookupError, ScryfallClient, _image_url, copy_variants, render_card


MAX_REQUEST_BYTES = 2 * 1024 * 1024


class DeckSystemHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, database, token=None):
        super().__init__(address, DeckSystemHandler)
        self.database = database
        self.client = ScryfallClient(database.path.parent / "cache")
        self.token = token


class DeckSystemHandler(BaseHTTPRequestHandler):
    server: DeckSystemHTTPServer

    def do_GET(self):
        self._handle(self._get)

    def do_POST(self):
        self._handle(self._post)

    def do_DELETE(self):
        self._handle(self._delete)

    def _handle(self, operation):
        try:
            operation()
        except FileExistsError as exc:
            self._json(409, {"error": str(exc)})
        except CardLookupError as exc:
            self._json(502, {"error": str(exc)})
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            self._json(400, {"error": str(exc) or "Invalid request."})
        except OSError as exc:
            logging.exception("DeckSystem web request failed")
            self._json(500, {"error": f"File or network operation failed: {exc}"})
        except Exception:
            logging.exception("Unexpected DeckSystem web request failure")
            self._json(500, {"error": "Unexpected server error. Check the server log."})

    def _get(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/":
            self._page()
            return
        if not parsed.path.startswith("/api/"):
            self._json(404, {"error": "Not found."})
            return
        if not self._authorized():
            return
        parts = parsed.path.split("/")
        query = parse_qs(parsed.query)
        if parsed.path == "/api/stats":
            self._json(200, asdict(self.server.database.statistics()))
        elif parsed.path == "/api/decks":
            decks = sort_decks(self.server.database.decks(query.get("search", [""])[0]),
                               query.get("sort", ["name"])[0],
                               query.get("descending", ["false"])[0].lower() == "true")
            self._json(200, {"decks": [self._deck_data(deck) for deck in decks],
                             "color_options": COLOR_GROUPS})
        elif len(parts) == 4 and parts[2] == "decks":
            deck_id = self._integer(parts[3], "deck ID")
            deck = next((item for item in self.server.database.decks() if item.deck_id == deck_id), None)
            if deck is None:
                raise ValueError("The selected deck no longer exists.")
            self._json(200, {"deck": self._deck_data(deck),
                             "cards": self.server.database.deck_cards(deck_id)})
        elif parsed.path == "/api/cards":
            view = query.get("view", ["all"])[0]
            deck_id = self._optional_integer(query.get("deck_id", [None])[0], "deck ID")
            filters = {"all": None, "pool": True, "pool-deck": True, "non-pool": False}
            if view not in filters:
                raise ValueError("Unknown card view.")
            if view in ("pool-deck", "non-pool") and deck_id is None:
                raise ValueError("Select a deck for this card view.")
            by_deck = view != "all" and deck_id is not None
            cards = self.server.database.card_summaries(
                query.get("search", [""])[0], filters[view], deck_id if by_deck else None)
            self._json(200, {"cards": [{"name": card.name, "in_pool": card.in_pool,
                                        "deck_count": card.deck_count} for card in cards]})
        elif len(parts) == 4 and parts[2] == "cards":
            self._card_detail(unquote(parts[3]))
        elif len(parts) == 5 and parts[2] == "cards" and parts[4] == "image":
            self._card_image(unquote(parts[3]), query)
        elif len(parts) == 5 and parts[2] == "cards" and parts[4] == "printings":
            self._printings(unquote(parts[3]))
        else:
            self._json(404, {"error": "Not found."})

    def _post(self):
        parsed = urlsplit(self.path)
        if not parsed.path.startswith("/api/"):
            self._json(404, {"error": "Not found."})
            return
        if not self._authorized():
            return
        parts = parsed.path.split("/")
        if parsed.path == "/api/decks":
            payload = self._read_json()
            list_text = payload.get("list_text")
            if not isinstance(list_text, str):
                raise ValueError("Enter a deck list.")
            if not all(isinstance(payload.get(key), str) for key in ("name", "color", "mark_color")):
                raise ValueError("Deck name, color, and mark color must be text.")
            deck_id = self._optional_integer(payload.get("deck_id"), "deck ID")
            position = self._integer(payload.get("position"), "slot")
            cards = parse_text(list_text)
            saved_id = self.server.database.save_deck(
                payload.get("name", ""), payload.get("color", ""), position,
                payload.get("mark_color", ""), cards, deck_id)
            self._json(200, {"deck_id": saved_id})
        elif len(parts) == 5 and parts[2] == "cards" and parts[4] == "unique":
            card_name = unquote(parts[3])
            payload = self._read_json()
            deck_id = self._integer(payload.get("deck_id"), "deck ID")
            unique = payload.get("unique")
            self.server.database.set_deck_printing(card_name, deck_id, unique, None)
            self._json(200, {"ok": True})
        elif len(parts) == 5 and parts[2] == "cards" and parts[4] == "printing":
            card_name = unquote(parts[3])
            payload = self._read_json()
            group_id = payload.get("group")
            group = self._card_group(card_name, group_id)
            printing_id = payload.get("printing_id")
            if printing_id is not None:
                if not isinstance(printing_id, str):
                    raise ValueError("Printing ID must be text.")
                printing_id = str(uuid.UUID(printing_id))
            if group_id == "shared":
                self.server.database.set_shared_printing(card_name, printing_id)
            else:
                self.server.database.set_deck_printing(
                    card_name, group["memberships"][0].deck.deck_id, True, printing_id)
            self._json(200, {"ok": True})
        elif len(parts) == 5 and parts[2] == "cards" and parts[4] == "export":
            self._export(unquote(parts[3]), self._read_json())
        else:
            self._json(404, {"error": "Not found."})

    def _delete(self):
        parsed = urlsplit(self.path)
        if not self._authorized():
            return
        parts = parsed.path.split("/")
        if len(parts) != 4 or parts[2] != "decks":
            self._json(404, {"error": "Not found."})
            return
        self.server.database.delete_deck(self._integer(parts[3], "deck ID"))
        self._json(200, {"ok": True})

    def _page(self):
        page = web_root() / "index.html"
        data = page.read_bytes()
        self._send(200, data, "text/html; charset=utf-8")

    def _authorized(self):
        if self.server.token is None:
            return True
        supplied = self.headers.get("Authorization", "")
        expected = f"Bearer {self.server.token}"
        if hmac.compare_digest(supplied, expected):
            return True
        self._json(401, {"error": "Enter the server access token to continue."})
        return False

    def _read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Send this request as application/json.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Invalid request length.") from exc
        if not 0 < length <= MAX_REQUEST_BYTES:
            raise ValueError("Request body must be between 1 byte and 2 MB.")
        try:
            value = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Request body must contain valid JSON.") from exc
        if not isinstance(value, dict):
            raise ValueError("Request body must be a JSON object.")
        return value

    def _card_detail(self, name):
        memberships = self.server.database.memberships(name)
        if not memberships:
            raise ValueError("Card is no longer in any deck.")
        groups = []
        shared = [item for item in memberships if not item.unique_printing]
        if shared:
            groups.append(self._group_data("shared", "Shared copies", shared,
                                           self.server.database.shared_printing(name), name))
        for member in memberships:
            if member.unique_printing:
                group_id = f"deck:{member.deck.deck_id}"
                groups.append(self._group_data(group_id, f"Deck only: {member.deck.name}",
                                               [member], member.printing_id, name))
        self._json(200, {
            "name": name,
            "memberships": [{"deck_id": item.deck.deck_id, "deck_name": item.deck.name,
                             "quantity": item.quantity, "unique_printing": item.unique_printing}
                            for item in memberships],
            "groups": groups,
        })

    def _group_data(self, group_id, title, memberships, printing_id, name):
        pool = (group_id == "shared"
                and bool(self.server.database.card_summaries(name, in_pool=True)))
        return {
            "id": group_id,
            "title": title,
            "printing_id": printing_id,
            "pool": pool,
            "variants": [{"first": start, "count": count}
                         for start, count, _marks in copy_variants(memberships)],
        }

    def _card_group(self, name, group_id):
        if not isinstance(group_id, str):
            raise ValueError("Select a copies group.")
        memberships = self.server.database.memberships(name)
        if group_id == "shared":
            selected = [item for item in memberships if not item.unique_printing]
            printing_id = self.server.database.shared_printing(name) if selected else None
        elif group_id.startswith("deck:"):
            deck_id = self._integer(group_id[5:], "deck ID")
            selected = [item for item in memberships
                        if item.deck.deck_id == deck_id and item.unique_printing]
            printing_id = selected[0].printing_id if selected else None
        else:
            raise ValueError("Unknown copies group.")
        if not selected:
            raise ValueError("The selected copies group no longer exists.")
        return {"memberships": selected, "printing_id": printing_id}

    def _card_image(self, name, query):
        group_id = query.get("group", ["shared"])[0]
        variant_index = self._integer(query.get("variant", ["0"])[0], "variant")
        group = self._card_group(name, group_id)
        image, _printing = self.server.client.card_image(name, group["printing_id"])
        variants = copy_variants(group["memberships"])
        if not 0 <= variant_index < len(variants):
            raise ValueError("The selected copy variant no longer exists.")
        _start, _count, marks = variants[variant_index]
        pool = self._group_data(group_id, "", group["memberships"], group["printing_id"], name)["pool"]
        output = io.BytesIO()
        render_card(image, marks, pool=pool).save(output, format="PNG")
        self._send(200, output.getvalue(), "image/png")

    def _printings(self, name):
        available = []
        for printing in self.server.client.printings(name):
            if ("paper" in printing.get("games", [])
                    and printing.get("image_status") not in ("missing", "placeholder")
                    and _image_url(printing) and printing.get("id")):
                available.append({
                    "id": printing["id"],
                    "date": printing.get("released_at", "?"),
                    "set_name": printing.get("set_name", "?"),
                    "set": printing.get("set", "?"),
                    "collector_number": printing.get("collector_number", "?"),
                    "language": printing.get("lang", "?"),
                })
        available.sort(key=lambda item: (item["date"], item["set_name"],
                                         item["collector_number"]))
        self._json(200, {"printings": available})

    def _export(self, name, payload):
        group = self._card_group(name, payload.get("group"))
        image, _printing = self.server.client.card_image(name, group["printing_id"])
        variants = copy_variants(group["memberships"])
        pool = self._group_data(payload["group"], "", group["memberships"],
                                group["printing_id"], name)["pool"]
        safe_name = self._safe_filename(name)
        if payload["group"] != "shared":
            member = group["memberships"][0]
            safe_name = self._safe_filename(f"{safe_name} - {member.deck.name}")
        if not safe_name:
            raise ValueError("Card name cannot be used as an export filename.")
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for start, count, marks in variants:
                for number in range(start, start + count):
                    image_bytes = io.BytesIO()
                    render_card(image, marks, pool=pool).save(image_bytes, format="PNG")
                    archive.writestr(f"{safe_name} - copy {number}.png", image_bytes.getvalue())
        self._send(200, output.getvalue(), "application/zip",
                   attachment=f"{safe_name}.zip")

    @staticmethod
    def _integer(value, label):
        if isinstance(value, bool):
            raise ValueError(f"{label.capitalize()} must be a whole number.")
        try:
            result = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label.capitalize()} must be a whole number.") from exc
        if isinstance(value, float) and not value.is_integer():
            raise ValueError(f"{label.capitalize()} must be a whole number.")
        return result

    @classmethod
    def _optional_integer(cls, value, label):
        return None if value is None else cls._integer(value, label)

    @staticmethod
    def _deck_data(deck):
        return {
            "deck_id": deck.deck_id,
            "name": deck.name,
            "color": deck.color,
            "position": deck.position,
            "mark_color": deck.mark_color,
            "slot": f'{"Left" if deck.position <= 32 else "Right"} '
                    f'{(deck.position - 1) % 32 + 1}',
        }

    def _json(self, status, value):
        self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    @staticmethod
    def _safe_filename(value):
        return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")

    def _send(self, status, body, content_type, attachment=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
        if attachment:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(attachment, safe='')}")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format_string, *args):
        logging.info("%s - %s", self.address_string(), format_string % args)


def web_root():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "web"


def _is_loopback(host):
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _lan_addresses():
    try:
        return sorted({address for address in socket.gethostbyname_ex(socket.gethostname())[2]
                       if not ipaddress.ip_address(address).is_loopback})
    except (OSError, ValueError):
        return []


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the DeckSystem browser app.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address; use 0.0.0.0 for home-network access")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default=os.environ.get("DECKSYSTEM_TOKEN"),
                        help="access token (or set DECKSYSTEM_TOKEN)")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not _is_loopback(args.host) and not args.token:
        parser.error("A token is required when listening beyond this computer. "
                     "Use --token or set DECKSYSTEM_TOKEN.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = DeckSystemHTTPServer((args.host, args.port), DeckDatabase(), args.token)
    addresses = _lan_addresses() if args.host in ("0.0.0.0", "::") else [args.host]
    print("DeckSystem is running. Open one of these addresses on this computer or phone:")
    for address in addresses or [args.host]:
        print(f"  http://{address}:{server.server_port}")
    if args.token:
        print("Enter the access token in the page to use the app.")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping DeckSystem.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
