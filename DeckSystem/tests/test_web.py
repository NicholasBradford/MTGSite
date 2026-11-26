import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from PIL import Image

from db.deck_db import DeckDatabase
from web_server import DeckSystemHTTPServer


class WebServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = DeckDatabase(Path(self.temp.name) / "db" / "deck.db")
        self.database.save_deck("Alpha", "Blue", 1, "#ff0000", {"Island": 2})
        self.database.save_deck("Beta", "Green", 2, "#00ff00", {"Island": 1})
        self.server = DeckSystemHTTPServer(("127.0.0.1", 0), self.database, "test-token")
        self.server.client.card_image = lambda _name, _printing_id=None: (
            Image.new("RGB", (200, 320), "#123456"), {"released_at": "2020-01-01"})
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, method="GET", payload=None, token="test-token"):
        headers = {}
        body = None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        request = urllib.request.Request(self.base + path, data=body, headers=headers, method=method)
        return urllib.request.urlopen(request)

    def test_api_requires_token_and_lists_decks(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/decks", token="")
        self.assertEqual(error.exception.code, 401)
        response = self.request("/api/decks")
        data = json.load(response)
        self.assertEqual([deck["name"] for deck in data["decks"]], ["Alpha", "Beta"])
        self.assertIn("Azorius (WU)", data["color_options"])

    def test_stats_endpoint_requires_token_and_reflects_separate_copies(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/stats", token="")
        self.assertEqual(error.exception.code, 401)
        self.assertEqual(json.load(self.request("/api/stats")), {
            "deck_count": 2, "deck_cards": 3, "physical_cards": 2, "cards_saved": 1,
        })
        deck_id = self.database.decks()[1].deck_id
        self.database.set_deck_printing("Island", deck_id, True, None)
        self.assertEqual(json.load(self.request("/api/stats")), {
            "deck_count": 2, "deck_cards": 3, "physical_cards": 3, "cards_saved": 0,
        })

    def test_create_and_update_deck_through_api(self):
        result = json.load(self.request("/api/decks", method="POST", payload={
            "name": "Gamma", "color": "Red", "position": 3,
            "mark_color": "#ffffff", "list_text": "3 Plains",
        }))
        deck_id = result["deck_id"]
        details = json.load(self.request(f"/api/decks/{deck_id}"))
        self.assertEqual(details["cards"], [["Plains", 3]])
        json.load(self.request("/api/decks", method="POST", payload={
            "deck_id": deck_id, "name": "Gamma", "color": "Red",
            "position": 3, "mark_color": "#ffffff", "list_text": "1 Swamp",
        }))
        self.assertEqual(self.database.deck_cards(deck_id), [("Swamp", 1)])

    def test_pool_image_and_download_include_marker(self):
        response = self.request("/api/cards/Island/image?group=shared&variant=0")
        with Image.open(io.BytesIO(response.read())) as rendered:
            self.assertEqual(rendered.getpixel((199, 12)), (255, 255, 255))
        archive = self.request("/api/cards/Island/export", method="POST",
                               payload={"group": "shared"})
        with zipfile.ZipFile(io.BytesIO(archive.read())) as files:
            self.assertEqual(len(files.namelist()), 2)
            with Image.open(io.BytesIO(files.read(files.namelist()[0]))) as exported:
                self.assertEqual(exported.getpixel((199, 12)), (255, 255, 255))

    def test_pool_by_deck_filter_and_required_deck(self):
        response = self.request("/api/cards?view=pool-deck&deck_id=1")
        self.assertEqual(json.load(response)["cards"][0]["name"], "Island")
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request("/api/cards?view=pool-deck")
        self.assertEqual(error.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
