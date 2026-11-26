import sqlite3, os, re, time, requests, tempfile
from flask import Blueprint, render_template, request, abort, redirect, url_for, flash
from flask_login import login_required, current_user
from services.feature_flags import require_feature
from functools import wraps
# Import your database connection utility here, e.g., get_db
from db.db_manager import get_db          
from ScryfallFetcher import ScryfallFetcher

# Initialize Blueprint
edh_bp = Blueprint('edh', __name__, template_folder='templates')

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            abort(403) # Forbidden
        return f(*args, **kwargs)
    return decorated_function

def resolve_card_by_name(card_name, db, fetcher):
    """
    Checks if a card exists in the DB by name. 
    If not, fetches its set/collector info from Scryfall and uses ScryfallFetcher to add it.
    """
    # 1. Check local DB first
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
        
    # 2. Not in DB - Ping Scryfall by exact name
    print(f"Card not found locally. Resolving '{card_name}' via Scryfall API...")
    
    # Scryfall API requires a slight delay to respect rate limits (10 requests / second)
    time.sleep(0.1) 
    
    # Use exact match. (Scryfall handles "Face A // Face B" syntax cleanly)
    api_url = 'https://api.scryfall.com/cards/named'
    response = requests.get(api_url, params={'exact': card_name}, headers={'User-Agent': 'MTG-Collection-Tracker/1.0'}, timeout=20)
    
    if response.status_code == 200:
        data = response.json()
        set_code = data.get('set')
        collector_number = str(data.get('collector_number'))
        
        # 3. Trigger your existing ScryfallFetcher tool
        print(f"Found {card_name} in set {set_code.upper()} #{collector_number}. Downloading...")
        scryfall_id = fetcher.fetch_and_add(set_code, collector_number)
        
        return scryfall_id
    else:
        print(f"WARNING: Could not find '{card_name}' on Scryfall. Skipping.")
        return None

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
            match = re.match(r'^(\d+)\s+(.+)$', line)
            
            if match:
                qty = int(match.group(1))
                name = match.group(2).strip()
                decklist_data.append((qty, name, current_category))
            else:
                # If it doesn't start with a number, it's a category header
                # Clean up formatting like "Commander" -> "Commander"
                clean_cat = re.sub(r'\[.*?\]\s*', '', line).strip()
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
    if request.method == 'POST':
        if 'file' not in request.files:
            return "No file part", 400
            
        file = request.files['file']
        if file.filename == '':
            return "No selected file", 400
        
        # Required Form Fields
        deck_name = request.form.get('deck_name')
        color_identity = request.form.get('color_identity')
        commander_name = request.form.get('commander_name')
        
        if not all([deck_name, color_identity, commander_name]):
            return "Missing required deck details.", 400
        
        # A client filename must never control a server filesystem path.
        try:
            with tempfile.TemporaryDirectory(prefix='mtg-deck-') as upload_folder:
                file_path = os.path.join(upload_folder, 'deck.txt')
                file.save(file_path)
                process_and_import_deck(file_path, deck_name, color_identity, commander_name)
            return "Deck Imported Successfully!"
        except Exception as e:
            return f"Failed to import deck: {str(e)}", 500

    return render_template('edh_import.html')

@edh_bp.route('/edh/gallery')
@require_feature("edh_decks")
def edh_gallery():
    """Renders the EDH Gallery View with integrated Challenge Dashboard."""
    db = get_db() 
    
    decks = db.cursor.execute('''
        SELECT 
            d.deck_id, 
            d.deck_name, 
            d.color_identity, 
            cd.name AS commander_name, 
            cp.image_url
        FROM edh_decks d
        JOIN card_printings cp ON d.commander_scryfall_id = cp.scryfall_id
        JOIN card_definitions cd ON cp.oracle_id = cd.oracle_id
        ORDER BY d.deck_name DESC
    ''').fetchall()
    
    # Fetch challenge dashboard data
    challenge_decks = db.cursor.execute('''
        SELECT 
            d.deck_id,
            d.deck_name, 
            d.color_identity,
            cs.slot_id,
            cs.lifecycle,
            COUNT(gr.game_id) as game_count,
            SUM(CASE WHEN gr.result = 'W' THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN gr.result = 'L' THEN 1 ELSE 0 END) as losses,
            SUM(CASE WHEN gr.result = 'D' THEN 1 ELSE 0 END) as draws
        FROM challenge_slots cs
        LEFT JOIN edh_decks d ON cs.edh_deck_id = d.deck_id
        LEFT JOIN game_records gr ON d.deck_id = gr.edh_deck_id
        GROUP BY cs.slot_id
        ORDER BY cs.slot_id
    ''').fetchall()
    
    challenge_dashboard = {
        'decks': challenge_decks,
        'slots_filled': sum(1 for d in challenge_decks if d['deck_id'] is not None),
        'total_games': sum(d['game_count'] or 0 for d in challenge_decks),
    }
    
    db.close()
    return render_template('edh_gallery.html', decks=decks, challenge_dashboard=challenge_dashboard)

@edh_bp.route('/edh/view/<deck_name>')
@require_feature("edh_decks")
def edh_view(deck_name):
    """Renders a specific EDH Deck matching the URL path name, categorized with collection status."""
    if not deck_name:
        abort(404, description="Deck name is required.")
        
    db = get_db()
    
    # 1. Get Deck & Commander Info (including new metadata columns)
    deck = db.cursor.execute('''
        SELECT 
            d.deck_id, 
            d.deck_name, 
            d.color_identity, 
            d.description,
            d.deck_status,
            d.last_played,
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
    mana_curve = {0: 0, 1: 0, 2: 0, 3: 0, 4: 0, 5: 0, '6+': 0}
    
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
        
        if cat != 'Lands':
            cmc = int(card['cmc']) if card['cmc'] is not None else 0
            if cmc >= 6:
                mana_curve['6+'] += card['quantity_needed']
            else:
                mana_curve[cmc] += card['quantity_needed']

    # CRITICAL: Moved db.close() to AFTER the loop completes!
    db.close()

    total_non_lands = sum(mana_curve.values())
    mana_curve_percentages = {
        k: (v / total_non_lands * 100) if total_non_lands > 0 else 0 
        for k, v in mana_curve.items()
    }

    active_categories = {k: v for k, v in categorized_cards.items() if len(v) > 0}

    return render_template(
        'edh_detail.html', 
        deck=deck, 
        cards=active_categories, 
        mana_curve=mana_curve_percentages
    )
    
@edh_bp.route('/deck/<int:deck_id>/update-metadata', methods=['POST'])
@login_required
@admin_required
def update_deck_metadata(deck_id):
    """Update deck metadata: description, status, last_played."""
    db = get_db()
    
    # Fetch the deck to get its name for redirect
    deck_row = db.cursor.execute(
        "SELECT deck_name FROM edh_decks WHERE deck_id = ?", 
        (deck_id,)
    ).fetchone()
    
    if not deck_row:
        db.close()
        abort(404, description="Deck not found.")
    
    deck_name = deck_row['deck_name']
    
    # Get form data
    description = request.form.get('description', '').strip()
    deck_status = request.form.get('deck_status', 'active').strip()
    update_last_played = request.form.get('update_last_played', 'off') == 'on'
    
    # Validate status
    valid_statuses = ['active', 'retired', 'testing', 'paused']
    if deck_status not in valid_statuses:
        deck_status = 'active'
        flash('Invalid status selected. Defaulting to active.', 'warning')
    
    # Build update query
    if update_last_played:
        from datetime import datetime
        last_played_str = datetime.now().isoformat()
        db.cursor.execute('''
            UPDATE edh_decks 
            SET description = ?, deck_status = ?, last_played = ?, updated_at = CURRENT_TIMESTAMP
            WHERE deck_id = ?
        ''', (description, deck_status, last_played_str, deck_id))
        flash(f'Deck metadata updated. Last played: now.', 'success')
    else:
        db.cursor.execute('''
            UPDATE edh_decks 
            SET description = ?, deck_status = ?, updated_at = CURRENT_TIMESTAMP
            WHERE deck_id = ?
        ''', (description, deck_status, deck_id))
        flash('Deck metadata updated.', 'success')
    
    db.commit()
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


# ============================================================================
# PHASE 3: COPY-TO-DECK LINKING ENDPOINTS
# ============================================================================

@edh_bp.route('/deck/<int:deck_id>/checklist')
@login_required
def deck_checklist(deck_id):
    """Generate and display deck checklist with linked copies grouped by location."""
    db = get_db()
    try:
        # Get deck info
        deck = db.cursor.execute(
            "SELECT deck_id, deck_name, edh_color FROM edh_decks WHERE deck_id = ?",
            (deck_id,)
        ).fetchone()
        
        if not deck:
            abort(404, description="Deck not found")
        
        # Get all required cards for the deck
        cards = db.cursor.execute("""
            SELECT DISTINCT cd.scryfall_id, cd.card_name
            FROM card_definitions cd
            WHERE cd.deck_id = ?
            ORDER BY cd.card_name
        """, (deck_id,)).fetchall()
        
        checklist = {
            "deck_info": {
                "deck_id": deck['deck_id'],
                "deck_name": deck['deck_name'],
                "edh_color": deck['edh_color']
            },
            "groups": {},
            "summary": {"total": 0, "linked": 0, "missing": 0}
        }
        
        for card in cards:
            scryfall_id, card_name = card['scryfall_id'], card['card_name']
            
            # Get existing links for this card
            links = db.cursor.execute("""
                SELECT copy_link_id, inventory_copy_id, is_primary
                FROM copy_links
                WHERE edh_deck_id = ? AND edh_deck_card_scryfall_id = ?
                ORDER BY is_primary DESC, copy_link_id
            """, (deck_id, scryfall_id)).fetchall()
            
            group_name = "Missing"
            if links:
                # Get primary link's location
                primary = next((l for l in links if l['is_primary']), links[0])
                inv = db.cursor.execute(
                    "SELECT i.location_id, l.location_name FROM inventory i "
                    "LEFT JOIN locations l ON i.location_id = l.location_id "
                    "WHERE i.instance_id = ?",
                    (primary['inventory_copy_id'],)
                ).fetchone()
                if inv:
                    group_name = inv['location_name'] or f"Location {inv['location_id']}"
            
            if group_name not in checklist["groups"]:
                checklist["groups"][group_name] = []
            
            card_entry = {
                "card_name": card_name,
                "scryfall_id": scryfall_id,
                "linked": len(links),
                "missing": 0 if links else 1,
                "links": [dict(link) for link in links]
            }
            
            checklist["groups"][group_name].append(card_entry)
            checklist["summary"]["total"] += 1
            checklist["summary"]["linked"] += min(1, len(links))
            if not links:
                checklist["summary"]["missing"] += 1
        
        return render_template('edh/deck-checklist.html', checklist=checklist)
    
    finally:
        db.close()


@edh_bp.route('/deck/<int:deck_id>/link-copy', methods=['POST'])
@login_required
@admin_required
def link_copy_to_deck(deck_id):
    """Manually link an inventory copy to a deck card."""
    db = get_db()
    try:
        inventory_copy_id = request.form.get('inventory_copy_id', type=int)
        scryfall_id = request.form.get('scryfall_id')
        
        if not inventory_copy_id or not scryfall_id:
            return {'error': 'Missing inventory_copy_id or scryfall_id'}, 400
        
        # Mark inventory as in_deck
        db.cursor.execute(
            "UPDATE inventory SET in_deck = 1 WHERE instance_id = ?",
            (inventory_copy_id,)
        )
        
        # Create link
        db.cursor.execute("""
            INSERT INTO copy_links 
            (inventory_copy_id, edh_deck_id, edh_deck_card_scryfall_id, is_primary, source)
            VALUES (?, ?, ?, ?, ?)
        """, (inventory_copy_id, deck_id, scryfall_id, True, 'manual'))
        
        link_id = db.cursor.lastrowid
        db.commit()
        
        return {'success': True, 'link_id': link_id}, 200
    
    except Exception as e:
        db.cursor.execute("ROLLBACK")
        return {'error': str(e)}, 500
    finally:
        db.close()


@edh_bp.route('/deck/<int:deck_id>/unlink-copy/<int:link_id>', methods=['POST'])
@login_required
@admin_required
def unlink_copy_from_deck(deck_id, link_id):
    """Remove a link between inventory copy and deck."""
    db = get_db()
    try:
        # Get the inventory copy
        link = db.cursor.execute(
            "SELECT inventory_copy_id FROM copy_links WHERE copy_link_id = ?",
            (link_id,)
        ).fetchone()
        
        if not link:
            return {'error': 'Link not found'}, 404
        
        inventory_id = link['inventory_copy_id']
        
        # Delete the link
        db.cursor.execute(
            "DELETE FROM copy_links WHERE copy_link_id = ?",
            (link_id,)
        )
        
        # Check if this inventory copy has other links
        other_links = db.cursor.execute(
            "SELECT COUNT(*) as cnt FROM copy_links WHERE inventory_copy_id = ?",
            (inventory_id,)
        ).fetchone()
        
        # If no other links, mark as not in deck
        if other_links['cnt'] == 0:
            db.cursor.execute(
                "UPDATE inventory SET in_deck = 0 WHERE instance_id = ?",
                (inventory_id,)
            )
        
        db.commit()
        return {'success': True}, 200
    
    except Exception as e:
        db.cursor.execute("ROLLBACK")
        return {'error': str(e)}, 500
    finally:
        db.close()


@edh_bp.route('/deck/<int:deck_id>/auto-match', methods=['POST'])
@login_required
@admin_required
def auto_match_copies(deck_id):
    """Auto-match unlinked copies to deck requirements."""
    db = get_db()
    try:
        result = {"matched": 0, "skipped": 0, "errors": [], "matches": []}
        
        # Get deck requirements
        cards = db.cursor.execute("""
            SELECT DISTINCT cd.scryfall_id, cd.card_name
            FROM card_definitions cd
            WHERE cd.deck_id = ?
        """, (deck_id,)).fetchall()
        
        for card in cards:
            scryfall_id, card_name = card['scryfall_id'], card['card_name']
            
            # Check if already linked
            existing = db.cursor.execute(
                "SELECT COUNT(*) as cnt FROM copy_links WHERE edh_deck_id = ? AND edh_deck_card_scryfall_id = ?",
                (deck_id, scryfall_id)
            ).fetchone()
            
            if existing['cnt'] > 0:
                continue
            
            # Find best available copy (NM, non-foil preferred)
            best_copy = db.cursor.execute("""
                SELECT i.instance_id, i.location_id, i.condition, i.finish
                FROM inventory i
                WHERE i.scryfall_id = ? AND i.in_deck = 0 AND i.is_surplus = 0
                ORDER BY 
                    CASE WHEN i.condition = 'NM' THEN 0 ELSE 1 END,
                    CASE WHEN i.finish = 'nonfoil' THEN 0 ELSE 1 END,
                    i.instance_id
                LIMIT 1
            """, (scryfall_id,)).fetchone()
            
            if best_copy:
                # Create link
                db.cursor.execute(
                    "UPDATE inventory SET in_deck = 1 WHERE instance_id = ?",
                    (best_copy['instance_id'],)
                )
                
                db.cursor.execute("""
                    INSERT INTO copy_links 
                    (inventory_copy_id, edh_deck_id, edh_deck_card_scryfall_id, is_primary, source)
                    VALUES (?, ?, ?, ?, ?)
                """, (best_copy['instance_id'], deck_id, scryfall_id, True, 'auto'))
                
                result["matched"] += 1
                result["matches"].append({
                    "card_name": card_name,
                    "copy_id": best_copy['instance_id']
                })
            else:
                result["skipped"] += 1
        
        db.commit()
        return result, 200
    
    except Exception as e:
        db.cursor.execute("ROLLBACK")
        return {'error': str(e)}, 500
    finally:
        db.close()


@edh_bp.route('/api/deck/<int:deck_id>/links-json')
@login_required
def deck_links_json(deck_id):
    """Export deck links as JSON for external tools (DeckSystem, etc)."""
    db = get_db()
    try:
        deck = db.cursor.execute(
            "SELECT deck_id, deck_name FROM edh_decks WHERE deck_id = ?",
            (deck_id,)
        ).fetchone()
        
        if not deck:
            return {'error': 'Deck not found'}, 404
        
        links = db.cursor.execute("""
            SELECT cl.copy_link_id, cl.inventory_copy_id, cl.edh_deck_card_scryfall_id, 
                   cl.is_primary, i.finish
            FROM copy_links cl
            JOIN inventory i ON cl.inventory_copy_id = i.instance_id
            WHERE cl.edh_deck_id = ?
            ORDER BY cl.edh_deck_card_scryfall_id, cl.is_primary DESC
        """, (deck_id,)).fetchall()
        
        return {
            "deck_id": deck['deck_id'],
            "deck_name": deck['deck_name'],
            "links": [dict(link) for link in links]
        }, 200
    
    finally:
        db.close()


# ============================================================================
# PHASE 4: CHALLENGE INTEGRATION ENDPOINTS
# ============================================================================

@edh_bp.route('/challenge/dashboard')
@login_required
def challenge_dashboard():
    """Display challenge progress dashboard for all decks."""
    db = get_db()
    try:
        # Get all decks with challenge slot assignments
        decks = db.cursor.execute("""
            SELECT ed.deck_id, ed.deck_name, ed.challenge_slot_id, ed.external_deck_id,
                   cs.color_identity, cs.lifecycle, cs.milestones_json,
                   COUNT(gr.game_id) as game_count,
                   SUM(CASE WHEN gr.result = 'W' THEN 1 ELSE 0 END) as wins,
                   SUM(CASE WHEN gr.result = 'L' THEN 1 ELSE 0 END) as losses,
                   SUM(CASE WHEN gr.result = 'D' THEN 1 ELSE 0 END) as draws
            FROM edh_decks ed
            LEFT JOIN challenge_slots cs ON ed.challenge_slot_id = cs.slot_id
            LEFT JOIN game_records gr ON ed.deck_id = gr.edh_deck_id
            GROUP BY ed.deck_id
            ORDER BY cs.color_identity, ed.deck_name
        """).fetchall()
        
        dashboard = {
            "decks": [dict(deck) for deck in decks],
            "total_decks": len(decks),
            "slots_filled": sum(1 for d in decks if d['challenge_slot_id'])
        }
        
        return render_template('edh/challenge-dashboard.html', dashboard=dashboard)
    
    finally:
        db.close()


@edh_bp.route('/challenge/<int:slot_id>')
@login_required
def challenge_slot_detail(slot_id):
    """View challenge slot details with deck, copies, and game history."""
    db = get_db()
    try:
        # Get slot info
        slot = db.cursor.execute(
            "SELECT * FROM challenge_slots WHERE slot_id = ?",
            (slot_id,)
        ).fetchone()
        
        if not slot:
            abort(404, description="Challenge slot not found")
        
        # Get assigned deck
        deck = db.cursor.execute(
            "SELECT * FROM edh_decks WHERE challenge_slot_id = ?",
            (slot_id,)
        ).fetchone()
        
        # Get copies linked to this deck
        copies = []
        if deck:
            copies = db.cursor.execute("""
                SELECT i.instance_id, i.scryfall_id, cd.card_name, i.finish, i.condition,
                       l.location_name
                FROM copy_links cl
                JOIN inventory i ON cl.inventory_copy_id = i.instance_id
                JOIN card_definitions cd ON cd.scryfall_id = i.scryfall_id
                LEFT JOIN locations l ON i.location_id = l.location_id
                WHERE cl.edh_deck_id = ?
            """, (deck['deck_id'],)).fetchall()
        
        # Get game history
        games = []
        if deck:
            games = db.cursor.execute("""
                SELECT * FROM game_records 
                WHERE edh_deck_id = ?
                ORDER BY game_date DESC
                LIMIT 20
            """, (deck['deck_id'],)).fetchall()
        
        return render_template(
            'edh/challenge-slot-detail.html',
            slot=dict(slot) if slot else None,
            deck=dict(deck) if deck else None,
            copies=[dict(c) for c in copies],
            games=[dict(g) for g in games]
        )
    
    finally:
        db.close()


@edh_bp.route('/deck/<int:deck_id>/games')
@login_required
def deck_game_history(deck_id):
    """Display game history for a deck."""
    db = get_db()
    try:
        deck = db.cursor.execute(
            "SELECT * FROM edh_decks WHERE deck_id = ?",
            (deck_id,)
        ).fetchone()
        
        if not deck:
            abort(404, description="Deck not found")
        
        games = db.cursor.execute("""
            SELECT * FROM game_records 
            WHERE edh_deck_id = ?
            ORDER BY game_date DESC
        """, (deck_id,)).fetchall()
        
        # Calculate stats
        stats = {
            "total": len(games),
            "wins": sum(1 for g in games if g['result'] == 'W'),
            "losses": sum(1 for g in games if g['result'] == 'L'),
            "draws": sum(1 for g in games if g['result'] == 'D')
        }
        
        if stats["total"] > 0:
            stats["win_rate"] = round(100 * stats["wins"] / stats["total"], 1)
        
        return render_template(
            'edh/game-history.html',
            deck=dict(deck) if deck else None,
            games=[dict(g) for g in games],
            stats=stats
        )
    
    finally:
        db.close()


@edh_bp.route('/admin/challenge-import', methods=['GET', 'POST'])
@login_required
@admin_required
def challenge_import():
    """Import challenge slot data and game records."""
    db = get_db()
    try:
        if request.method == 'GET':
            return render_template('admin/challenge-import.html')
        
        # POST: Handle import
        file = request.files.get('file')
        if not file:
            return {'error': 'No file provided'}, 400
        
        import json
        try:
            data = json.load(file.stream)
        except json.JSONDecodeError:
            return {'error': 'Invalid JSON format'}, 400
        
        result = {"imported": 0, "skipped": 0, "errors": []}
        
        # Import challenge slots
        for slot_data in data.get('slots', []):
            try:
                # Check if slot exists
                existing = db.cursor.execute(
                    "SELECT slot_id FROM challenge_slots WHERE slot_id = ?",
                    (slot_data.get('slot_id'),)
                ).fetchone()
                
                if existing:
                    result["skipped"] += 1
                    continue
                
                # Create new slot
                db.cursor.execute("""
                    INSERT INTO challenge_slots 
                    (slot_id, color_identity, lifecycle, milestones_json)
                    VALUES (?, ?, ?, ?)
                """, (
                    slot_data.get('slot_id'),
                    slot_data.get('color_identity'),
                    slot_data.get('lifecycle', 'active'),
                    json.dumps(slot_data.get('milestones', {}))
                ))
                result["imported"] += 1
            
            except Exception as e:
                result["errors"].append(f"Slot {slot_data.get('slot_id')}: {str(e)}")
        
        # Import game records
        for game_data in data.get('games', []):
            try:
                db.cursor.execute("""
                    INSERT OR IGNORE INTO game_records
                    (edh_deck_id, game_date, result, opponent_count, notes)
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    game_data.get('edh_deck_id'),
                    game_data.get('game_date'),
                    game_data.get('result'),
                    game_data.get('opponent_count', 0),
                    game_data.get('notes')
                ))
            
            except Exception as e:
                result["errors"].append(f"Game: {str(e)}")
        
        db.commit()
        return result, 200
    
    finally:
        db.close()