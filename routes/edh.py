import sqlite3, os, re, time, requests, tempfile
from itertools import combinations
from flask import Blueprint, render_template, request, abort, redirect, url_for, flash
from flask_login import login_required, current_user
from services.feature_flags import require_feature
from functools import wraps
# Import your database connection utility here, e.g., get_db
from db.db_manager import get_db          
from ScryfallFetcher import ScryfallFetcher

# Initialize Blueprint
edh_bp = Blueprint('edh', __name__, template_folder='templates')

CHALLENGE_COLOR_ORDER = 'WUBRG'
CHALLENGE_IDENTITY_NAMES = {
    'W': 'White', 'U': 'Blue', 'B': 'Black', 'R': 'Red', 'G': 'Green',
    'WU': 'Azorius', 'WB': 'Orzhov', 'WR': 'Boros', 'WG': 'Selesnya',
    'UB': 'Dimir', 'UR': 'Izzet', 'UG': 'Simic',
    'BR': 'Rakdos', 'BG': 'Golgari', 'RG': 'Gruul',
    'WUB': 'Esper', 'WUR': 'Jeskai', 'WUG': 'Bant',
    'WBR': 'Mardu', 'WBG': 'Abzan', 'WRG': 'Naya',
    'UBR': 'Grixis', 'UBG': 'Sultai', 'URG': 'Temur', 'BRG': 'Jund',
    'WUBR': 'Artifice', 'WUBG': 'Growth', 'WURG': 'Altruism',
    'WBRG': 'Aggression', 'UBRG': 'Chaos',
    'WUBRG': 'Domain','C': 'Colorless',
}
CHALLENGE_IDENTITY_CODES = ['C'] + [
    ''.join(identity)
    for size in range(1, len(CHALLENGE_COLOR_ORDER) + 1)
    for identity in combinations(CHALLENGE_COLOR_ORDER, size)
]
CHALLENGE_BUILD_PHASES = (
    'Open', 'Assigned', 'Brewing', 'Designed', 'Building',
    'Goldfishing', 'Playtest', 'Active',
)


def _normalize_color_identity(value):
    value = str(value or '').upper()
    identity = ''.join(color for color in CHALLENGE_COLOR_ORDER if color in value)
    return identity or 'C'


def _color_identity_label(identity):
    return CHALLENGE_IDENTITY_NAMES.get(identity, identity)

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            abort(403) # Forbidden
        return f(*args, **kwargs)
    return decorated_function

def lookup_scryfall_card(card_name):
    """Look up an exact card name on Scryfall."""
    time.sleep(0.1)
    response = requests.get(
        'https://api.scryfall.com/cards/named',
        params={'exact': card_name},
        headers={'User-Agent': 'MTG-Collection-Tracker/1.0'},
        timeout=20,
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) and data.get('object') != 'error' else None


def color_identity_from_scryfall(card_data):
    """Return the Scryfall color identity in WUBRG order, or C for colorless."""
    colors = card_data.get('color_identity') or []
    return ''.join(color for color in CHALLENGE_COLOR_ORDER if color in colors) or 'C'


def resolve_card_by_name(card_name, db, fetcher, scryfall_data=None):
    """Resolve a local printing or add the matching Scryfall printing."""
    db.cursor.execute('''
        SELECT cp.scryfall_id 
        FROM card_printings cp
        JOIN card_definitions cd ON cp.oracle_id = cd.oracle_id
        WHERE cd.name = ? 
        LIMIT 1
    ''', (card_name,))
    res = db.cursor.fetchone()
    
    if res:
        return res['scryfall_id']

    card_data = scryfall_data or lookup_scryfall_card(card_name)
    if not card_data:
        return None
    set_code = card_data.get('set')
    collector_number = card_data.get('collector_number')
    if not set_code or collector_number is None:
        return None
    return fetcher.fetch_and_add(set_code, str(collector_number))

def parse_decklist_file(file_path):
    """
    Parses a text decklist. 
    Returns a list of tuples: (quantity, card_name, category)
    """
    decklist_data = []
    current_category = "Mainboard" # Default category
    
    with open(file_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line: 
                continue
            
            # Match lines that start with a number (e.g., "1 Sol Ring")
            match = re.match(r'^(\d+)\s*[xX]?\s*(.+)$', line)
            
            if match:
                qty = int(match.group(1))
                name = match.group(2).strip()
                # Common exports append the printing after the card name,
                # e.g. "1 Sol Ring (CMM) 396". Resolve by oracle name here.
                name = re.sub(r'\s+\([A-Za-z0-9]{2,6}\)\s+\S+$', '', name).strip()
                decklist_data.append((qty, name, current_category))
            else:
                # If it doesn't start with a number, it's a category header
                clean_cat = re.sub(r'^\s*(//|#)\s*', '', line).strip()
                clean_cat = clean_cat.strip('[]').strip()
                if clean_cat:
                    current_category = clean_cat
                    
    return decklist_data


# --- Main Import Logic ---

def process_and_import_deck(file_path, deck_name, color_identity, commander_name):
    """Orchestrates parsing the file, fetching missing data, and saving to the DB."""
    
    # Use the CardDB class directly so it plays nicely with ScryfallFetcher
    db = get_db() 
    fetcher = ScryfallFetcher(db,setting=1)
    
    try:
        # 1. Ensure Commander is in DB (Required for foreign key)
        commander_scryfall_id = resolve_card_by_name(commander_name, db, fetcher)
        if not commander_scryfall_id:
            raise ValueError(f"Could not resolve Commander '{commander_name}'. Import aborted.")
        
        resolved_cards = []
        for qty, card_name, category in parse_decklist_file(file_path):
            if qty < 1:
                raise ValueError(f"Invalid quantity for '{card_name}'.")
            scryfall_id = resolve_card_by_name(card_name, db, fetcher)
            if not scryfall_id:
                raise ValueError(f"Could not resolve '{card_name}'. Import aborted.")
            resolved_cards.append((scryfall_id, qty, category))

        db.cursor.execute('''
            INSERT INTO edh_decks (deck_name, commander_scryfall_id, color_identity)
            VALUES (?, ?, ?)
        ''', (deck_name, commander_scryfall_id, color_identity))
        deck_id = db.cursor.lastrowid
        for scryfall_id, qty, category in resolved_cards:
            db.cursor.execute('''
                INSERT INTO edh_deck_cards (deck_id, scryfall_id, quantity, category)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(deck_id, scryfall_id) DO UPDATE SET quantity = quantity + excluded.quantity
            ''', (deck_id, scryfall_id, qty, category))

        db.commit()
        print(f"Deck '{deck_name}' imported successfully.")
        
    except Exception as e:
        print(f"Error during import: {e}")
        db.conn.rollback() # Ensure partial data isn't saved on failure
        raise e
    finally:
        db.close()

def get_available_card_location(self, scryfall_id):
    query = '''
        SELECT 
            i.instance_id,
            i.scryfall_id,
            i.finish,
            i.purchase_price,
            i.added,
            l.location_id,
            cp.set_code,
            s.set_name,
            l.name AS location_name
        FROM inventory i
        LEFT JOIN locations l ON i.location_id = l.location_id
        LEFT JOIN card_printings cp on i.scryfall_id = cp.scryfall_id
        LEFT JOIN sets s on s.set_code = cp.set_code
        WHERE i.scryfall_id = ? 
          AND (i.in_deck = 0 OR i.in_deck IS NULL)
        ORDER BY 
            i.purchase_price ASC,  -- Prioritize the cheapest version first
            i.added DESC           -- Tie-breaker: most recently added
        LIMIT 1
    '''
    
    result = self.cursor.execute(query, (scryfall_id,)).fetchone()
    return result

# --- Routes ---

@edh_bp.route('/edh/import', methods=['GET', 'POST'])
@login_required
@admin_required
@require_feature("edh_decks")
def import_deck():
    """Create the commander entry; the decklist is uploaded from its detail page."""
    if request.method == 'POST':
        commander_name = (request.form.get('commander_name') or '').strip()
        deck_name = (request.form.get('deck_name') or '').strip()
        if not commander_name:
            flash('Enter a commander name.', 'error')
            return render_template('edh_import.html', commander_name=commander_name, deck_name=deck_name)

        try:
            commander_data = lookup_scryfall_card(commander_name)
            if not commander_data:
                raise ValueError(f'Could not find "{commander_name}" on Scryfall. Check the spelling and try again.')

            canonical_name = commander_data.get('name') or commander_name
            deck_name = deck_name or canonical_name
            if len(deck_name) > 255:
                raise ValueError('Deck name must be 255 characters or fewer.')
            color_identity = color_identity_from_scryfall(commander_data)

            db = get_db()
            try:
                duplicate = db.cursor.execute(
                    'SELECT 1 FROM edh_decks WHERE deck_name = ? LIMIT 1',
                    (deck_name,),
                ).fetchone()
                if duplicate:
                    raise ValueError(f'A deck named "{deck_name}" already exists.')

                fetcher = ScryfallFetcher(db, setting=1)
                commander_scryfall_id = resolve_card_by_name(
                    canonical_name,
                    db,
                    fetcher,
                    scryfall_data=commander_data,
                )
                if not commander_scryfall_id:
                    raise ValueError(f'Could not add "{canonical_name}" to the card database.')

                db.cursor.execute('''
                    INSERT INTO edh_decks (deck_name, commander_scryfall_id, color_identity)
                    VALUES (?, ?, ?)
                ''', (deck_name, commander_scryfall_id, color_identity))
                db.commit()
            except Exception:
                db.conn.rollback()
                raise
            finally:
                db.close()

            flash(f'Added {canonical_name} with {color_identity} color identity. Upload its decklist below.', 'success')
            return redirect(url_for('edh.edh_view', deck_name=deck_name))
        except (ValueError, requests.RequestException) as error:
            flash(f'Commander was not added: {error}', 'error')
        except Exception:
            flash('Commander could not be added because of a database or card import error.', 'error')

    return render_template(
        'edh_import.html',
        commander_name=(request.form.get('commander_name') or '').strip(),
        deck_name=(request.form.get('deck_name') or '').strip(),
    )

@edh_bp.route('/deck/<int:deck_id>/replace-decklist', methods=['POST'])
@login_required
@admin_required
@require_feature("edh_decks")
def replace_decklist(deck_id):
    """Replace an existing deck's card list from a text decklist upload."""
    db = get_db()
    deck = db.cursor.execute(
        "SELECT deck_id, deck_name FROM edh_decks WHERE deck_id = ?",
        (deck_id,)
    ).fetchone()
    if not deck:
        db.close()
        abort(404, description="Deck not found.")

    upload = request.files.get('file')
    if not upload or not upload.filename:
        flash('Choose a .txt decklist to upload.', 'error')
        db.close()
        return redirect(url_for('edh.edh_view', deck_name=deck['deck_name']))

    try:
        with tempfile.TemporaryDirectory(prefix='mtg-deck-refresh-') as upload_folder:
            file_path = os.path.join(upload_folder, 'deck.txt')
            upload.save(file_path)
            parsed_cards = parse_decklist_file(file_path)

        if not parsed_cards:
            raise ValueError('No decklist entries were found in that file.')

        fetcher = ScryfallFetcher(db, setting=1)
        resolved = {}
        for quantity, card_name, category in parsed_cards:
            if quantity < 1:
                raise ValueError(f'Invalid quantity for {card_name}.')
            scryfall_id = resolve_card_by_name(card_name, db, fetcher)
            if not scryfall_id:
                raise ValueError(f'Could not resolve "{card_name}". The existing decklist was kept.')

            if scryfall_id in resolved:
                resolved[scryfall_id]['quantity'] += quantity
            else:
                resolved[scryfall_id] = {
                    'quantity': quantity,
                    'category': category,
                }

        # Resolve every card before touching the saved list. The delete and
        # replacement inserts then commit together, so a DB error preserves it.
        db.conn.execute('BEGIN IMMEDIATE')
        db.cursor.execute('DELETE FROM edh_deck_cards WHERE deck_id = ?', (deck_id,))
        db.cursor.executemany('''
            INSERT INTO edh_deck_cards (deck_id, scryfall_id, quantity, category)
            VALUES (?, ?, ?, ?)
        ''', [
            (deck_id, scryfall_id, card['quantity'], card['category'])
            for scryfall_id, card in resolved.items()
        ])
        db.commit()
        flash(f"Updated {deck['deck_name']} with {len(resolved)} decklist entries.", 'success')
    except Exception as e:
        db.conn.rollback()
        flash(f'Decklist was not updated: {e}', 'error')
    finally:
        db.close()

    return redirect(url_for('edh.edh_view', deck_name=deck['deck_name']))

@edh_bp.route('/edh/gallery')
@require_feature("edh_decks")
def edh_gallery():
    """Renders the EDH gallery and its simple 32-identity tracker."""
    db = get_db() 
    
    decks = db.cursor.execute('''
        SELECT 
            d.deck_id, 
            d.deck_name, 
            d.color_identity, 
            d.build_phase,
            cd.name AS commander_name, 
            cp.image_url
        FROM edh_decks d
        JOIN card_printings cp ON d.commander_scryfall_id = cp.scryfall_id
        JOIN card_definitions cd ON cp.oracle_id = cd.oracle_id
        ORDER BY d.deck_name DESC
    ''').fetchall()
    
    db.close()

    decks_by_identity = {}
    for row in decks:
        deck = dict(row)
        identity = _normalize_color_identity(deck.get('color_identity'))
        decks_by_identity.setdefault(identity, []).append(deck)

    phase_codes = {
        'Open': 'OP',
        'Assigned': 'AS',
        'Brewing': 'BR',
        'Designed': 'DS',
        'Building': 'BL',
        'Goldfishing': 'GF',
        'Playtest': 'PT',
        'Active': 'AC',
    }

    identity_slots = [
        {
            'code': identity,
            'label': _color_identity_label(identity),
            'decks': decks_by_identity.get(identity, []),
        }
        for identity in CHALLENGE_IDENTITY_CODES
    ]
    filled_identity_count = sum(bool(slot['decks']) for slot in identity_slots)

    return render_template(
        'edh_gallery.html',
        decks=decks,
        identity_slots=identity_slots,
        filled_identity_count=filled_identity_count,
        phase_codes=phase_codes,
        gallery_view='identities' if request.args.get('view') == 'identities' else 'decks',
    )

@edh_bp.route('/edh/view/<deck_name>')
@require_feature("edh_decks")
def edh_view(deck_name):
    """Renders a specific EDH Deck matching the URL path name, categorized with collection status."""
    if not deck_name:
        abort(404, description="Deck name is required.")
        
    db = get_db()
    
    # 1. Get Deck & Commander Info
    deck = db.cursor.execute('''
        SELECT 
            d.deck_id, 
            d.deck_name, 
            d.color_identity, 
            d.build_phase,
            cd.name AS commander_name, 
            cp.image_url
        FROM edh_decks d
        JOIN card_printings cp ON d.commander_scryfall_id = cp.scryfall_id
        JOIN card_definitions cd ON cp.oracle_id = cd.oracle_id
        WHERE d.deck_name = ?
    ''', (deck_name,)).fetchone()

    if not deck:
        db.close()
        abort(404, description=f"Deck '{deck_name}' not found.")

    # 2. Get Deck Cards & Collection Status (Added cd.oracle_id to SELECT)
    cards_data = db.cursor.execute('''
        SELECT 
            dc.scryfall_id, 
            cd.name, 
            cd.mana_cost,
            cd.cmc,
            cd.type_line,
            cd.oracle_id,
            dc.quantity AS quantity_needed,
            
            (
                SELECT COUNT(i.instance_id) 
                FROM inventory i
                JOIN card_printings inv_cp ON i.scryfall_id = inv_cp.scryfall_id
                WHERE inv_cp.oracle_id = cd.oracle_id
            ) AS quantity_owned

        FROM edh_deck_cards dc
        LEFT JOIN card_printings cp ON dc.scryfall_id = cp.scryfall_id
        LEFT JOIN card_definitions cd ON cp.oracle_id = cd.oracle_id
        WHERE dc.deck_id = ? AND cd.name != ?
        ORDER BY cd.cmc ASC, cd.name ASC
    ''', (deck['deck_id'], deck['commander_name'])).fetchall()
    
    # 3. Process Data for Jinja Rendering
    categorized_cards = {
        'Creatures': [], 'Artifacts': [], 'Enchantments': [], 
        'Planeswalkers': [], 'Battles': [], 'Instants': [], 
        'Sorceries': [], 'Lands': [], 'Other': []
    }
    
    for row in cards_data:
        card = dict(row)
        
        # --- NEW INVENTORY LOCATION LOOKUP ---
        # Look up the location for the cheapest/newest available copy.
        # We match on `oracle_id` so that ANY physical printing of the card you own works.
        # Look up the location for the cheapest/newest available copy.
        best_copy = db.cursor.execute('''
            SELECT 
                l.name AS location_name,
                i.purchase_price,
                s.set_name              -- FETCH THE SET NAME
            FROM inventory i
            JOIN card_printings cp ON i.scryfall_id = cp.scryfall_id
            LEFT JOIN locations l ON i.location_id = l.location_id
            LEFT JOIN sets s ON cp.set_code = s.set_code    -- JOIN THE SETS TABLE
            WHERE cp.oracle_id = ? 
              AND (i.in_deck = 0 OR i.in_deck IS NULL)
            ORDER BY 
                i.purchase_price ASC,  
                i.added DESC           
            LIMIT 1
        ''', (card['oracle_id'],)).fetchone()

        if best_copy:
            card['available_location'] = best_copy['location_name'] or "Unassigned"
            card['available_price'] = best_copy['purchase_price']
            card['set_name'] = best_copy['set_name']        
        else:
            card['available_location'] = "Unavailable"
            card['available_price'] = None
            card['set_name'] = None                         
        # -------------------------------------

        type_line = card.get('type_line', '') or ''
        
        if 'Land' in type_line:
            cat = 'Lands'
        elif 'Creature' in type_line:
            cat = 'Creatures'
        elif 'Planeswalker' in type_line:
            cat = 'Planeswalkers'
        elif 'Battle' in type_line:
            cat = 'Battles'
        elif 'Instant' in type_line:
            cat = 'Instants'
        elif 'Sorcery' in type_line:
            cat = 'Sorceries'
        elif 'Enchantment' in type_line:
            cat = 'Enchantments'
        elif 'Artifact' in type_line:
            cat = 'Artifacts'
        else:
            cat = 'Other'

        card['is_owned'] = card['quantity_owned'] >= card['quantity_needed']
        categorized_cards[cat].append(card)
        

    # CRITICAL: Moved db.close() to AFTER the loop completes!
    db.close()

    active_categories = {k: v for k, v in categorized_cards.items() if len(v) > 0}

    return render_template(
        'edh_detail.html', 
        deck=deck,
        cards=active_categories,
        build_phases=CHALLENGE_BUILD_PHASES,
    )


@edh_bp.route('/deck/<int:deck_id>/build-phase', methods=['POST'])
@login_required
@admin_required
@require_feature("edh_decks")
def update_deck_build_phase(deck_id):
    phase = (request.form.get('build_phase') or '').strip()
    if phase not in CHALLENGE_BUILD_PHASES:
        abort(400, description="Invalid Commander build phase.")

    db = get_db()
    try:
        deck = db.cursor.execute(
            "SELECT deck_name FROM edh_decks WHERE deck_id = ?",
            (deck_id,),
        ).fetchone()
        if not deck:
            abort(404, description="Commander deck not found.")

        db.cursor.execute(
            "UPDATE edh_decks SET build_phase = ? WHERE deck_id = ?",
            (phase, deck_id),
        )
        db.commit()
        flash(f"Updated {deck['deck_name']} to {phase}.", 'success')
        deck_name = deck['deck_name']
    except Exception:
        db.conn.rollback()
        raise
    finally:
        db.close()

    return redirect(url_for('edh.edh_view', deck_name=deck_name))
    
@edh_bp.route('/deck/<int:deck_id>/add/<string:scryfall_id>', methods=['POST'])
@login_required
@admin_required
def add_card_to_deck(deck_id, scryfall_id):
    """Increments the quantity of a card in the deck."""
    db = get_db()
    
    # 1. Fetch deck_name for the redirect 
    deck_row = db.cursor.execute("SELECT deck_name FROM edh_decks WHERE deck_id = ?", (deck_id,)).fetchone()
    if not deck_row:
        db.close()
        abort(404, description="Deck not found.")
    deck_name = deck_row['deck_name']
    
    # 2. Increment existing quantity
    db.cursor.execute("""
        UPDATE edh_deck_cards 
        SET quantity = quantity + 1 
        WHERE deck_id = ? AND scryfall_id = ?
    """, (deck_id, scryfall_id))
    
    # 3. If rowcount is 0, the card wasn't in the deck. We INSERT it.
    if db.cursor.rowcount == 0:
        db.cursor.execute("""
            INSERT INTO edh_deck_cards (deck_id, scryfall_id, quantity, category) 
            VALUES (?, ?, 1, 'Mainboard')
        """, (deck_id, scryfall_id))
        flash('Card added to deck.', 'success')
    else:
        flash('Card quantity increased.', 'success')

    db.commit()
    db.close()
    
    # Redirect back to the view using the Blueprint format
    return redirect(url_for('edh.edh_view', deck_name=deck_name))


@edh_bp.route('/deck/<int:deck_id>/remove/<string:scryfall_id>', methods=['POST'])
@login_required
@admin_required
def remove_card_from_deck(deck_id, scryfall_id):
    """Decrements the quantity of a card in the deck or removes it if 0."""
    db = get_db()

    # 1. Fetch deck_name for the redirect
    deck_row = db.cursor.execute("SELECT deck_name FROM edh_decks WHERE deck_id = ?", (deck_id,)).fetchone()
    if not deck_row:
        db.close()
        abort(404, description="Deck not found.")
    deck_name = deck_row['deck_name']

    # 2. Retrieve current quantity
    row = db.cursor.execute("""
        SELECT quantity 
        FROM edh_deck_cards 
        WHERE deck_id = ? AND scryfall_id = ?
    """, (deck_id, scryfall_id)).fetchone()

    if row:
        current_qty = row['quantity'] if isinstance(row, dict) else row[0]
        
        if current_qty > 1:
            db.cursor.execute("""
                UPDATE edh_deck_cards 
                SET quantity = quantity - 1 
                WHERE deck_id = ? AND scryfall_id = ?
            """, (deck_id, scryfall_id))
            flash('Card quantity decreased.', 'success')
        else:
            db.cursor.execute("""
                DELETE FROM edh_deck_cards 
                WHERE deck_id = ? AND scryfall_id = ?
            """, (deck_id, scryfall_id))
            flash('Card removed from deck.', 'success')
            
        db.commit()
    else:
        flash('Card not found in deck.', 'error')

    db.close()
    return redirect(url_for('edh.edh_view', deck_name=deck_name))

@edh_bp.route('/deck/<int:deck_id>/add_by_name', methods=['POST'])
@login_required
@admin_required
def add_card_to_deck_by_name(deck_id):
    """Adds a card to a deck via a typed text string, resolving missing data via Scryfall."""
    card_name = request.form.get('card_name')
    if not card_name:
        flash('Please enter a card name.', 'error')
        return redirect(url_for('edh.edh_gallery'))

    db = get_db()
    
    # 1. Fetch deck_name for the redirect
    deck_row = db.cursor.execute("SELECT deck_name FROM edh_decks WHERE deck_id = ?", (deck_id,)).fetchone()
    if not deck_row:
        db.close()
        abort(404, description="Deck not found.")
    deck_name = deck_row['deck_name']

    # 2. Resolve the card by name using your existing helper
    fetcher = ScryfallFetcher(db, setting=1)
    scryfall_id = resolve_card_by_name(card_name.strip(), db, fetcher)

    if not scryfall_id:
        flash(f"Could not find the card '{card_name}' on Scryfall. Check spelling.", 'error')
        db.close()
        return redirect(url_for('edh.edh_view', deck_name=deck_name))

    # 3. Add to deck (Increment quantity if it exists)
    db.cursor.execute("""
        UPDATE edh_deck_cards 
        SET quantity = quantity + 1 
        WHERE deck_id = ? AND scryfall_id = ?
    """, (deck_id, scryfall_id))
    
    # 4. If rowcount is 0, the card wasn't in the deck. We INSERT it.
    if db.cursor.rowcount == 0:
        db.cursor.execute("""
            INSERT INTO edh_deck_cards (deck_id, scryfall_id, quantity, category) 
            VALUES (?, ?, 1, 'Mainboard')
        """, (deck_id, scryfall_id))
        flash(f"'{card_name}' added to deck.", 'success')
    else:
        flash(f"Quantity of '{card_name}' increased.", 'success')

    db.commit()
    db.close()
    
    # Redirect back to the view
    return redirect(url_for('edh.edh_view', deck_name=deck_name))

@edh_bp.route('/edh/assign_card/<int:deck_id>/<oracle_id>', methods=['POST'])
@login_required
@admin_required
def assign_card_to_deck(deck_id, oracle_id):
    db = get_db()

    deck_row = db.cursor.execute("SELECT deck_name FROM edh_decks WHERE deck_id = ?", (deck_id,)).fetchone()
    if not deck_row:
        db.close()
        abort(404, description="Deck not found.")
    deck_name = deck_row['deck_name']
    
    # 1. Find the best available physical copy of this card
    best_copy = db.cursor.execute('''
        SELECT i.instance_id
        FROM inventory i
        JOIN card_printings cp ON i.scryfall_id = cp.scryfall_id
        WHERE cp.oracle_id = ? 
          AND (i.in_deck = 0 OR i.in_deck IS NULL)
          AND i.deck_id IS NULL
        ORDER BY i.purchase_price ASC, i.added DESC
        LIMIT 1
    ''', (oracle_id,)).fetchone()

    if not best_copy:
        flash("No available copies found in your inventory.", "error")
        db.close()
        return redirect(url_for('edh.edh_view', deck_name=deck_name))

    # 2. Lock this specific instance to the deck
    instance_id = best_copy['instance_id']
    
    db.cursor.execute('''
        UPDATE inventory 
        SET in_deck = 1,
            is_tradeable = 0,
            deck_id = ?, 
            location_id = NULL -- Optional: Remove it from its storage box
        WHERE instance_id = ?
    ''', (deck_id, instance_id))
    
    db.conn.commit()
    db.close()
    
    flash("Card successfully assigned to deck!", "success")
    return redirect(url_for('edh.edh_view', deck_name=deck_name))
