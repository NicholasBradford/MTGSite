"""Card lookup, copy assignments, and image rendering."""

import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
import zipfile
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, UnidentifiedImageError

from db.deck_db import name_key


API_ROOT = "https://api.scryfall.com"
USER_AGENT = "DeckSystem/1.0"
_request_lock = threading.Lock()
_last_api_request = 0.0
_blocked_until = 0.0


class CardLookupError(ValueError):
    pass


def copy_variants(memberships):
    """Return (first copy number, count, marks) for each distinct combination."""
    if not memberships:
        return []
    variants = []
    start = 1
    for end in sorted({membership.quantity for membership in memberships}):
        marks = tuple(m for m in memberships if m.quantity >= start)
        variants.append((start, end - start + 1, marks))
        start = end + 1
    return variants


def mark_coordinates(position, width, height):
    if not 1 <= position <= 64:
        raise ValueError("Slot must be between 1 and 64.")
    edge_slot = (position - 1) % 32
    # The photographed guide has a centered row of slots, not marks at the corners.
    if height >= 40:
        y = height * (45 + 10 * edge_slot) // 400
    else:
        y = height * (2 * edge_slot + 1) // 64
    length = max(2, round(width * 0.045))
    if position <= 32:
        return (0, y, length - 1, y)
    return (width - length, y, width - 1, y)


def render_card(image, marks, pool=False):
    image = image.convert("RGBA")
    width, height = image.size
    if width < 32 or height < 32:
        raise ValueError("Card image is too small to display 32 slots.")
    result = Image.new("RGBA", (width, height), "white")
    result.alpha_composite(image)
    draw = ImageDraw.Draw(result)
    alpha = image.getchannel("A")
    span = 0.8 if height >= 40 else 1.0
    pitch = max(1, int(height * span / 32))
    thickness = max(1, min(round(height * 0.012), pitch - 3))
    outline = 2 if pitch >= 4 else 0

    def edge_coordinates(position, y, bounds):
        """Clip a slot marker to the visible card edge on its side."""
        if position <= 32:
            left = bounds[0]
            return left, min(bounds[2] - 1, left + mark_coordinates(position, width, height)[2])
        right = bounds[2] - 1
        length = mark_coordinates(position, width, height)[2] - mark_coordinates(position, width, height)[0] + 1
        return max(bounds[0], right - length + 1), right

    occupied_positions = set()
    for membership in marks:
        position = membership.deck.position
        if not 1 <= position <= 64:
            raise ValueError("Slot must be between 1 and 64.")
        occupied_positions.add(position)

    # Add a subtle tick at every unused slot on both edges. Scryfall images are
    # usually opaque, so their visible edge is the image boundary; transparent
    # images use the alpha bounds for that row.
    guides = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    guide_draw = ImageDraw.Draw(guides)
    for position in range(1, 65):
        if position in occupied_positions:
            continue
        _x1, y, _x2, _ = mark_coordinates(position, width, height)
        bounds = alpha.crop((0, y, width, y + 1)).getbbox()
        if bounds is None:
            continue
        x1, x2 = edge_coordinates(position, y, bounds)
        guide_draw.line((x1, y, x2, y), fill=(230, 230, 230, 155), width=max(1, thickness // 3))
    result.alpha_composite(guides)
    draw = ImageDraw.Draw(result)
    
    for membership in marks:
        position = membership.deck.position
        _x1, y, _x2, _ = mark_coordinates(position, width, height)
        bounds = alpha.crop((0, y, width, y + 1)).getbbox()
        if bounds is None:
            raise ValueError(f"Card image has no visible edge at slot {position}.")
        x1, x2 = edge_coordinates(position, y, bounds)
        coordinates = (x1, y, x2, y)
        draw.line(coordinates, fill="black", width=thickness + outline)
        draw.line(coordinates, fill=membership.deck.mark_color, width=thickness)
    if pool:
        start = max(0, round(height * 0.02))
        end = min(height - 1, start + max(2, round(height * 0.055)))
        points = []
        for y in range(start, end + 1):
            bounds = alpha.crop((0, y, width, y + 1)).getbbox()
            if bounds is not None:
                points.append((bounds[2] - 1, y))
        if len(points) < 2:
            raise ValueError("Card image has no visible edge for the Pool marker.")
        draw.line(points, fill="black", width=thickness + outline)
        draw.line(points, fill="white", width=thickness)
    return result.convert("RGB")


def _image_url(printing):
    image_uris = printing.get("image_uris") or {}
    url = image_uris.get("png") or image_uris.get("large") or image_uris.get("normal")
    if url:
        return url
    faces = printing.get("card_faces") or []
    if faces:
        image_uris = faces[0].get("image_uris") or {}
        return image_uris.get("png") or image_uris.get("large") or image_uris.get("normal")
    return None


def choose_printing(printings):
    candidates = []
    for printing in printings:
        released = printing.get("released_at", "")
        if ("paper" in printing.get("games", []) and printing.get("image_status") not in ("missing", "placeholder")
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", released)
                and _image_url(printing)):
            candidates.append(printing)
    if not candidates:
        raise CardLookupError("No paper printing with an available image was found.")
    modern = [p for p in candidates if p["released_at"] >= "2016-01-01"]
    if modern:
        return min(modern, key=lambda p: (p["released_at"], p.get("id", "")))
    newest_date = max(p["released_at"] for p in candidates)
    return min((p for p in candidates if p["released_at"] == newest_date),
               key=lambda p: p.get("id", ""))


class ScryfallClient:
    def __init__(self, cache_dir):
        self.cache_dir = Path(cache_dir)

    def _fetch(self, url, accept):
        global _last_api_request, _blocked_until
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise CardLookupError("Scryfall returned an invalid URL.")
        is_api = parsed.hostname == "api.scryfall.com"
        if not is_api and not parsed.hostname.endswith(".scryfall.io"):
            raise CardLookupError("Scryfall returned an unexpected image host.")
        cache_path = self.cache_dir / hashlib.sha256(url.encode("utf-8")).hexdigest()
        try:
            if cache_path.exists() and time.time() - cache_path.stat().st_mtime < 86400:
                return cache_path.read_bytes()
            request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
            if is_api:
                with _request_lock:
                    now = time.monotonic()
                    if now < _blocked_until:
                        raise CardLookupError("Scryfall rate limit reached. Wait 30 seconds before trying again.")
                    time.sleep(max(0, 0.55 - (now - _last_api_request)))
                    try:
                        with urlopen(request, timeout=20) as response:
                            data = response.read()
                    except HTTPError as exc:
                        if exc.code == 429:
                            _blocked_until = time.monotonic() + 30
                        raise
                    finally:
                        _last_api_request = time.monotonic()
            else:
                with urlopen(request, timeout=20) as response:
                    data = response.read()
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.cache_dir, suffix=".tmp", delete=False) as file:
                    temporary = Path(file.name)
                    file.write(data)
                os.replace(temporary, cache_path)
            finally:
                if temporary is not None and temporary.exists():
                    temporary.unlink()
            return data
        except HTTPError as exc:
            if exc.code == 429:
                raise CardLookupError("Scryfall rate limit reached. Wait 30 seconds before trying again.") from exc
            raise CardLookupError(f"Scryfall returned HTTP {exc.code} for the requested card or image.") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise CardLookupError(f"Unable to retrieve or cache Scryfall data: {exc}") from exc

    def _json(self, url):
        try:
            return json.loads(self._fetch(url, "application/json"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise CardLookupError("Scryfall returned invalid JSON.") from exc

    def _card_cache_path(self, name, printing_id=None):
        key = name_key(name) if printing_id is None else name_key(name) + "\0" + str(uuid.UUID(printing_id))
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.cache_dir / "cards" / f"{digest}.zip"

    @staticmethod
    def _decode_image(data):
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
            return image
        except (UnidentifiedImageError, OSError) as exc:
            raise CardLookupError("The card image is unreadable.") from exc

    def _read_card_cache(self, path):
        try:
            with zipfile.ZipFile(path) as archive:
                printing = json.loads(archive.read("printing.json"))
                image_data = archive.read("image")
            if not isinstance(printing, dict) or not isinstance(printing.get("released_at"), str):
                raise ValueError("Invalid printing metadata")
            return self._decode_image(image_data), printing
        except (OSError, zipfile.BadZipFile, KeyError, ValueError, UnicodeDecodeError, CardLookupError) as exc:
            raise CardLookupError(f"Unable to read cached card image at {path}: {exc}. "
                                  "Remove this cache file and select the card again to download it.") from exc

    def _save_card_cache(self, path, printing, image_data):
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as file:
                temporary = Path(file.name)
                with zipfile.ZipFile(file, "w", compression=zipfile.ZIP_STORED) as archive:
                    archive.writestr("printing.json", json.dumps(printing, ensure_ascii=False))
                    archive.writestr("image", image_data)
            os.replace(temporary, path)
        except OSError as exc:
            raise CardLookupError(f"Unable to save card image locally: {exc}") from exc
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()

    def printings(self, name):
        named = self._json(f"{API_ROOT}/cards/named?{urlencode({'exact': name})}")
        url = named.get("prints_search_uri")
        if not url:
            raise CardLookupError("Scryfall did not return a printing search for this card.")
        printings = []
        seen = set()
        while url:
            if url in seen:
                raise CardLookupError("Scryfall returned a cyclic printing page.")
            seen.add(url)
            page = self._json(url)
            if not isinstance(page.get("data"), list):
                raise CardLookupError("Scryfall returned an invalid printing list.")
            printings.extend(page["data"])
            if page.get("has_more") and not page.get("next_page"):
                raise CardLookupError("Scryfall did not provide the next printing page.")
            url = page.get("next_page") if page.get("has_more") else None
        return printings

    def card_image(self, name, printing_id=None):
        try:
            cache_path = self._card_cache_path(name, printing_id)
        except ValueError as exc:
            raise CardLookupError("Invalid saved Scryfall printing ID.") from exc
        if cache_path.exists():
            return self._read_card_cache(cache_path)
        if printing_id is None:
            printing = choose_printing(self.printings(name))
        else:
            printing = self._json(f"{API_ROOT}/cards/{uuid.UUID(printing_id)}")
            named = self._json(f"{API_ROOT}/cards/named?{urlencode({'exact': name})}")
            same_oracle = bool(named.get("oracle_id") and named.get("oracle_id") == printing.get("oracle_id"))
            same_name = name_key(named.get("name", "")) == name_key(printing.get("name", "")) != ""
            if not (same_oracle or same_name):
                raise CardLookupError("The saved printing does not match the selected card.")
            if not _image_url(printing):
                raise CardLookupError("This printing has no available card image.")
        image_data = self._fetch(_image_url(printing), "image/*")
        image = self._decode_image(image_data)
        self._save_card_cache(cache_path, printing, image_data)
        return image, printing


def export_copies(directory, card_name, image, variants, pool=False):
    directory = Path(directory)
    if not directory.is_dir():
        raise ValueError("Choose an existing export folder.")
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", card_name).strip(" .")
    if not safe_name:
        raise ValueError("Card name cannot be used as an export filename.")
    outputs = []
    for start, count, marks in variants:
        for number in range(start, start + count):
            outputs.append((directory / f"{safe_name} - copy {number}.png", marks))
    if not outputs:
        raise ValueError("No card copies to export.")
    conflicts = [path.name for path, _ in outputs if path.exists()]
    if conflicts:
        raise FileExistsError(f"Export would overwrite existing files, including {conflicts[0]}. Choose another folder.")
    written = []
    try:
        for path, marks in outputs:
            with path.open("xb") as file:
                written.append(path)
                render_card(image, marks, pool=pool).save(file, format="PNG")
    except (OSError, ValueError) as exc:
        cleanup_errors = []
        for path in written:
            try:
                path.unlink()
            except OSError as cleanup_error:
                cleanup_errors.append(f"{path}: {cleanup_error}")
        if cleanup_errors:
            raise OSError(f"Export failed: {exc}. Could not remove partial files: {'; '.join(cleanup_errors)}") from exc
        raise
    return [path for path, _ in outputs]



