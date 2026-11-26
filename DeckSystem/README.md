# DeckSystem

DeckSystem is a local desktop application for recording Magic: The Gathering decks and producing images that mark the decks using each physical card copy.

## Setup and launch

Install Python 3 with Tkinter (included in the standard Windows Python installer), then run from the project folder:

```powershell
py -m pip install -r requirements.txt
py app.py
```

The app stores data in `db/deck.db`, relative to the application files rather than the working directory. Back up this file to preserve your decks. On first launch, the existing database schema is migrated without deleting records. If old data conflicts with the new constraints, startup reports the problem instead of discarding it. An old membership without a quantity is migrated as one copy; old decks receive black marks.

## Build a Windows executable

On Windows, install the build dependencies and run the PowerShell script from the project folder:

```powershell
py -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File .\build-exe.ps1
```

The script creates a standalone, windowed `dist\DeckSystem.exe` and a console `dist\DeckSystemServer.exe` using PyInstaller; Python is not required on the machine that runs either executable. It refuses to overwrite either existing executable. Move old executables aside or choose a different destination with `-OutputDirectory`. Intermediate files are stored in `.build`; `-BuildDirectory` changes that location.

The executable keeps its database and image cache in a `db` folder **beside the executable**, not inside it. Put the executable in a folder where you can write files, and keep the `db` folder with it when moving or backing it up. Replacing the executable does not replace the database. The build does not bundle your existing decks or cached images. To use your source installation's decks, close the app and copy the project's `db\deck.db` to `dist\db\deck.db` before launching the executable; copy `db\cache` as well if desired. Never overwrite an existing destination database unless you intend to replace those decks. Source and executable databases are separate unless you explicitly keep them in the same folder.

## Use and update DeckSystem from a phone

The browser app supports deck editing, deck-list imports, card and Pool browsing, separate deck-specific copies, printing selection, card previews, and ZIP downloads of marked card images. Start it on a computer on your home network. From the project folder, run:

```powershell
py web_server.py --host 0.0.0.0 --port 8765 --token "replace-with-a-long-random-token"
```

Or, after building, start `dist\DeckSystemServer.exe` with the same `--host`, `--port`, and `--token` arguments. The server prints the addresses to open; use the computer's home-network address on your phone while both are on the same Wi-Fi. Enter the token in the page to connect. If Windows Firewall prompts, allow access on private networks only. A token is required when listening on the network; for local-only use, omit `--host 0.0.0.0` and `--token`.

The access token is sent over plain HTTP, so use this only on a trusted private network; it does not encrypt traffic. Do not expose the server directly to the internet or configure router port forwarding. For access away from home, use a properly secured VPN or an HTTPS reverse proxy. Back up `db\deck.db` and `db\cache` as usual. The server uses the same adjacent `db` folder as the desktop executable, so running both from the same folder shares data. To update the server, stop it, replace `DeckSystemServer.exe` with the newly built version, and start it again; keep its `db` folder. The Pool marker is a short white vertical stripe at the top-right edge of Pool card previews and downloaded images.

## Decks and imports

Enter a unique deck name, a deck color (used for searching), an independent mark color, and a slot. The deck-color dropdown offers Colorless, the five mono colors, two-color guilds, three-color shards and wedges, four-color groups named for the missing color, and Five-color. You can also enter a custom label; existing labels are retained. Choose Red, Blue, Green, or Yellow for new marks. Existing custom mark colors are retained unless changed. The 64 slots comprise 32 positions on the right and 32 on the left, numbered from top to bottom. Each slot can belong to only one deck.

Click the **Deck**, **Deck color**, or **Slot** column heading to sort the deck list; click it again to reverse the order. The arrow shows the current direction. Color sorting uses the number of colors (zero through five), then group name; names and W/U/B/R/G color-code aliases are recognized case-insensitively, and custom labels follow the standard groups in ascending order. Slot sorting uses Right 1–32 followed by Left 1–32 in ascending order. Equal values are ordered by deck name. Sorting works with the deck search and does not change saved deck data.

Enter or edit the card list directly in the deck details, one quantity and name per line, then select **Save**. You can also use **Choose card list** to import a text or CSV file and edit it before saving. To replace a card, edit its line; add or remove lines or change quantities as needed. Invalid entries are reported with line numbers, and no changes are saved until the list is valid. Switching decks, starting a new deck, replacing an unsaved list, or closing prompts before discarding list edits. Printing settings for cards that remain in the deck are preserved. The deck search matches names and deck-color labels. Delete requires confirmation.

Files must be UTF-8. Text files contain one quantity and card name per line, for example:

```text
1 Adarkar Wastes
1 - Anguished Unmaking
3 Island
```

CSV files use quantity then name, with optional headers `quantity` (or `qty`) and `card name` (or `name`/`card`). Headered CSV can also put the name first. Quote names containing commas:

```csv
quantity,card name
1,"Hugh, First of Many"
3,Island
```

Duplicate names, ignoring case and Unicode normalization, are combined. Quantities must be positive whole numbers. Invalid rows are reported and no deck is changed. Card names are not verified online during import.

## System stats

The **Stats** tab in the desktop and browser apps shows the number of saved decks, the total card quantities across their lists, the physical cards needed to carry the whole system, and the difference saved by sharing. For each card, the physical count uses the largest quantity among decks sharing copies, plus the quantities of any separate deck-specific copies. Unsaved edits are not included. Open the tab or select **Refresh** to update the numbers.

## Card images

On the **Card images** tab, use **Show** to browse all cards, the full pool, **Pool by deck**, or **Non-pool by deck**. For either deck-specific view, select the deck from the dropdown. **Pool by deck** shows shared pool cards used by that deck, so you can find cards needing its mark after importing it. Shared copies are in the pool when at least two decks use them; deck-specific copies are separate from the pool. A card may appear in both the full pool and a deck's non-pool view if some decks use shared copies and that deck uses its own copies; it is not shown in that deck's pool view. Pool membership updates when deck lists change. Each list is ordered by the total number of decks containing the card, highest first, then alphabetically. The number in brackets is the total deck count; search works in every view.

Selecting a card automatically displays its image. The first lookup sends the card name to Scryfall and needs an internet connection; deck names and deck lists are not sent. The selected image and printing details are saved in `db/cache/cards` and reused across restarts without internet or an expiry. To fetch a fresh printing, remove the corresponding cache file (or the files in that folder) and select the card again. Other API responses are cached for 24 hours in `db/cache`.

The app uses Scryfall's exact-name search, obtains all available printing pages, and chooses the oldest paper printing dated 2016 or later with an image (excluding missing and placeholder images). If none exists, it uses the newest older paper printing with an image. Ties use the printing ID. For cards with separate face images, the first face is displayed. Lookup, download, or cache failures are reported; use **Retry image** to try again.

Use **Choose printing** to browse Scryfall paper printings for the currently selected copies group. A shared printing applies to all shared copies; **Default printing** returns that group to automatic selection. To reserve a separate printing for a deck, select that deck under **Deck**, check **Separate deck-specific copies**, then choose its **Deck only** group under **Copies** and select a printing. A deck-specific group is separate even when it uses the default printing and receives only that deck's mark. The setting applies to all copies of that card in the deck, and remains when replacing its list if the card is still present. Unchecking the box returns those copies to the shared group and clears the deck-specific printing choice. Printing selections and deck-specific settings persist across restarts.

Within the shared group, the number of physical copies is the largest quantity required by a participating deck. Copy N has a mark for every participating deck that needs at least N copies. For example, decks with 12 and 8 shared Islands need 12 physical copies: the first 8 have both marks and the other 4 have one. Deck-specific quantities are additional physical copies. Select a group and variant to preview its artwork and marks. **Export selected group** writes one PNG per physical copy in that group to the chosen folder; it refuses to overwrite existing files. Export each group separately.

Colored marks are drawn directly on the outer edges of the card image; transparent rounded corners are handled by following the visible edge. The 32 positions occupy the central 80% of each edge, and the short, outlined marks are sized to resemble the photographed marking guide. This is a visual approximation, not a calibrated physical template. Card images and data are provided by Scryfall and are associated with Wizards of the Coast.

## Tests

```powershell
py -m unittest discover -s tests -v
```
