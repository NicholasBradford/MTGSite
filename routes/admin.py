import os, datetime, time, requests, json
from flask import Blueprint, Response, request, flash, redirect, url_for, render_template, abort, jsonify, current_app
from functools import wraps
import ScryfallFetcher
from flask_login import login_required, current_user
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from db.db_manager import get_db
from services.inventory_organizer import (
    InventoryRuleError,
    build_inventory_plan,
    normalize_rules,
)
from update_planeswalkers import add_new_planeswalkers_to_tracker
try:
    from services.tcgcsv_prices import (
        resolve_local_price_snapshot_path,
        get_price_date_for_snapshot,
    )
except ImportError:
    # Keep admin dashboard functional on branches where snapshot helpers are not present.
    def resolve_local_price_snapshot_path(*args, **kwargs):
        return None

    def get_price_date_for_snapshot(snapshot_path):
        return None

admin_bp = Blueprint('admin', __name__)

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            abort(403) # Forbidden
        return f(*args, **kwargs)
    return decorated_function

@admin_bp.route('/admin')
@login_required
@admin_required
def admin():
    return render_template('admin.html')


@admin_bp.route('/admin/locations', methods=['GET', 'POST'])
@login_required
@admin_required
def manage_locations():
    manager = get_db()
    
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'add':
            name = request.form.get('location_name')
            manager.cursor.execute("INSERT INTO locations (name) VALUES (?)", (name,))
            manager.commit()
            flash(f"Added location: {name}")

        elif action == 'delete':
            loc_id = request.form.get('location_id')
            # Check if cards are still in this location first
            count = manager.cursor.execute("SELECT COUNT(*) FROM inventory WHERE location_id=?", (loc_id,)).fetchone()[0]
            if count == 0:
                manager.cursor.execute("DELETE FROM locations WHERE location_id=?", (loc_id,))
                manager.commit()
                flash("Location deleted.")
            else:
                flash(f"Cannot delete: {count} cards are still assigned here!", "error")

        elif action == 'update_id':
            old_id = request.form.get('old_id')
            new_id = request.form.get('new_id')
            new_name = request.form.get('new_name')
            
            try:
                # Defer FK checks until both parent and child IDs have moved.
                manager.cursor.execute("PRAGMA defer_foreign_keys = ON")
                # 1. Update the location record first
                manager.cursor.execute("UPDATE locations SET location_id=?, name=? WHERE location_id=?", (new_id, new_name, old_id))

                # 2. Immediately update the inventory to match
                manager.cursor.execute("UPDATE inventory SET location_id=? WHERE location_id=?", (new_id, old_id))

                manager.commit()
                flash(f"Location updated to ID {new_id} and Name '{new_name}'.")
            except Exception as e:
                manager.conn.rollback() # Roll back if the new ID already exists
                flash(f"Error: Could not change ID. {e}", "error")

        manager.close()
        return redirect(url_for('admin.manage_locations'))

    # GET: Fetch all locations and their card counts for insight
    query = """
        SELECT l.location_id, l.name, COUNT(i.instance_id) as card_count 
        FROM locations l 
        LEFT JOIN inventory i ON l.location_id = i.location_id 
        GROUP BY l.location_id
    """
    locations = manager.cursor.execute(query).fetchall()
    manager.close()
    return render_template("manage_locations.html", locations=locations)


def _inventory_organizer_page(manager, rules=None, plan=None, preview_token=None, error=None):
    locations = manager.cursor.execute(
        "SELECT location_id, name FROM locations ORDER BY LOWER(name)"
    ).fetchall()
    finishes = [row[0] for row in manager.cursor.execute(
        "SELECT DISTINCT finish FROM inventory WHERE finish IS NOT NULL AND TRIM(finish) != '' ORDER BY LOWER(finish)"
    ).fetchall()]
    return render_template(
        "inventory_organizer.html",
        locations=locations,
        finishes=finishes,
        rules=rules or [{}],
        plan=plan,
        preview_token=preview_token,
        organizer_error=error,
    )


def _inventory_organizer_signer():
    return URLSafeTimedSerializer(
        current_app.secret_key,
        salt="inventory-organizer-preview-v1",
    )


@admin_bp.route('/admin/inventory-organizer', methods=['GET', 'POST'])
@login_required
@admin_required
def inventory_organizer():
    manager = get_db()

    if request.method == 'GET':
        return _inventory_organizer_page(manager)

    rules_data = []
    try:
        submitted_rules = request.form.get("rules_json", "")
        if not submitted_rules:
            raise InventoryRuleError(
                "Rule data was not submitted. Reload the organizer page and try again."
            )
        try:
            rules_data = json.loads(submitted_rules)
        except json.JSONDecodeError as exc:
            raise InventoryRuleError(
                "The submitted rules could not be read. Reload the organizer page and try again."
            ) from exc

        locations = manager.cursor.execute(
            "SELECT location_id, name FROM locations"
        ).fetchall()
        finishes = [row[0] for row in manager.cursor.execute(
            "SELECT DISTINCT finish FROM inventory "
            "WHERE finish IS NOT NULL AND TRIM(finish) != ''"
        ).fetchall()]

        rules = normalize_rules(rules_data, locations, finishes)
        plan = build_inventory_plan(manager.cursor, rules)

        token = None
        if plan["change_count"]:
            token = _inventory_organizer_signer().dumps({
                "rules": rules,
                "digest": plan["digest"],
            })

        return _inventory_organizer_page(
            manager,
            rules=rules,
            plan=plan,
            preview_token=token,
        )
    except InventoryRuleError as exc:
        display_rules = rules_data if isinstance(rules_data, list) and rules_data else [{}]
        return _inventory_organizer_page(
            manager,
            rules=display_rules,
            error=str(exc),
        )


@admin_bp.route('/admin/inventory-organizer/apply', methods=['POST'])
@login_required
@admin_required
def apply_inventory_organizer_plan():
    manager = get_db()
    token = request.form.get("preview_token", "")

    try:
        payload = _inventory_organizer_signer().loads(token, max_age=1800)
        locations = manager.cursor.execute(
            "SELECT location_id, name FROM locations"
        ).fetchall()
        finishes = [row[0] for row in manager.cursor.execute(
            "SELECT DISTINCT finish FROM inventory "
            "WHERE finish IS NOT NULL AND TRIM(finish) != ''"
        ).fetchall()]
        rules = normalize_rules(payload.get("rules"), locations, finishes)

        manager.conn.execute("BEGIN IMMEDIATE")
        plan = build_inventory_plan(manager.cursor, rules)

        if plan["digest"] != payload.get("digest"):
            manager.conn.rollback()
            flash(
                "The collection changed after the preview. "
                "Review a fresh preview before applying.",
                "error",
            )
            return redirect(url_for('admin.inventory_organizer'))

        for change in plan["changes"]:
            manager.cursor.execute("""
                UPDATE inventory
                SET location_id = ?, is_tradeable = ?
                WHERE instance_id = ?
                  AND location_id IS ?
                  AND COALESCE(is_tradeable, 0) = ?
            """, (
                change["new_location_id"],
                change["new_tradeable"],
                change["instance_id"],
                change["old_location_id"],
                change["old_tradeable"],
            ))
            if manager.cursor.rowcount != 1:
                manager.conn.rollback()
                flash(
                    "A card changed while the plan was being applied. "
                    "Nothing was changed; preview again.",
                    "error",
                )
                return redirect(url_for('admin.inventory_organizer'))

        manager.commit()
        flash(f"Organizer updated {plan['change_count']} card copies.", "success")
        return redirect(url_for('admin.inventory_organizer'))

    except SignatureExpired:
        manager.conn.rollback()
        flash("That preview expired. Build a new preview before applying.", "error")
    except (BadSignature, InventoryRuleError, TypeError, ValueError) as exc:
        manager.conn.rollback()
        flash(f"Could not apply that preview: {exc}", "error")
    except Exception:
        manager.conn.rollback()
        current_app.logger.exception("Inventory organizer apply failed")
        flash("The organizer could not apply the plan. No changes were saved.", "error")

    return redirect(url_for('admin.inventory_organizer'))

def _fetch_scalar(manager, query, params=(), default=0):
    # Return a single scalar value without letting optional dashboard queries break the page.
    try:
        row = manager.cursor.execute(query, params).fetchone()
        if row is None:
            return default
        value = row[0]
        return default if value is None else value
    except Exception:
        return default


def _fetch_dict(manager, query, params=()):
    # Return one sqlite row as a dict, or an empty dict if the query cannot run.
    try:
        row = manager.cursor.execute(query, params).fetchone()
        return dict(row) if row else {}
    except Exception:
        return {}


def _fetch_dicts(manager, query, params=()):
    # Return sqlite rows as dicts, or an empty list if the query cannot run.
    try:
        return [dict(row) for row in manager.cursor.execute(query, params).fetchall()]
    except Exception:
        return []


def _file_size_mb(path):
    if not path:
        return "Unknown"
    try:
        return round(os.path.getsize(path) / (1024 * 1024), 2)
    except OSError:
        return "Unknown"


def _add_attention(attention_items, severity, label, count=None, detail=None, href=None):
    if count is None or count:
        attention_items.append({
            "severity": severity,
            "label": label,
            "count": count,
            "detail": detail,
            "href": href,
        })


@admin_bp.route('/admin/dashboard')
@login_required
@admin_required
def admin_dashboard():
    manager = get_db()
    growth = 0
    fall = 0
    total_cards = 0
    unique_cards = 0
    active_trades = []
    trades = []
    pending_trades = []
    zero_value_count = 0
    unassigned_cards = 0
    db_size_mb = "Unknown"

    try:
        # --- 1. EXISTING STATS (preserved) ---
        total_cards = manager.cursor.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
        unique_cards = manager.cursor.execute("SELECT COUNT(DISTINCT scryfall_id) FROM inventory").fetchone()[0]

        # --- 2. EXISTING DELICATE TRADE LOGIC (preserved) ---
        active_trades = manager.cursor.execute("SELECT * FROM trades WHERE status = 'Pending'").fetchall()
        trades = manager.cursor.execute('''
            SELECT t.*, u.username AS submitter_name
            FROM trades t
            JOIN users u ON t.user_id = u.user_id
            WHERE t.status = 'Pending'
            ORDER BY t.created_at ASC
        ''').fetchall()

        # Convert to a list of dicts so we can append items to them
        pending_trades = [dict(t) for t in trades]

        stocks = manager.cursor.execute('''
            WITH RankedPrices AS (
                SELECT
                    scryfall_id,
                    price_usd,
                    ROW_NUMBER() OVER(PARTITION BY scryfall_id ORDER BY scraped_at DESC) as rn
                FROM price_history
            ),
            PriceShifts AS (
                SELECT
                    curr.scryfall_id,
                    prev.price_usd AS old_price,
                    curr.price_usd AS new_price
                FROM RankedPrices curr
                JOIN RankedPrices prev
                    ON curr.scryfall_id = prev.scryfall_id
                    AND prev.rn = 2
                WHERE curr.rn = 1
            )
            SELECT
                SUM(CASE WHEN ps.old_price < 2 AND ps.new_price >= 2 THEN 1 ELSE 0 END) as total_growth,
                SUM(CASE WHEN ps.old_price >= 2 AND ps.new_price < 2 THEN 1 ELSE 0 END) as total_fall
            FROM (
                SELECT scryfall_id, finish
                FROM inventory
                GROUP BY scryfall_id, finish
                ) i
            JOIN PriceShifts ps ON i.scryfall_id = ps.scryfall_id
            WHERE
                (ps.old_price < 2 AND ps.new_price >= 2)
                OR
                (ps.old_price >= 2 AND ps.new_price < 2)
        ''').fetchone()
        growth = stocks['total_growth'] or 0
        fall = stocks['total_fall'] or 0

        # Fetch the requested cards for each trade
        for trade in pending_trades:
            reqs = manager.cursor.execute('''
                SELECT ti.quantity, ti.finish, cd.name, cp.set_code, cp.collector_number
                FROM trade_outbound_items ti
                JOIN card_printings cp ON ti.scryfall_id = cp.scryfall_id
                JOIN card_definitions cd ON cp.oracle_id = cd.oracle_id
                WHERE ti.trade_id = ?
            ''', (trade['trade_id'],)).fetchall()

            offers = manager.cursor.execute('''
                SELECT ti.scryfall_id, ti.quantity, ti.finish, cd.name, cp.set_code, cp.collector_number
                FROM trade_inbound_items ti
                LEFT JOIN card_printings cp ON ti.scryfall_id = cp.scryfall_id
                LEFT JOIN card_definitions cd ON cp.oracle_id = cd.oracle_id
                WHERE ti.trade_id = ?
            ''', (trade['trade_id'],)).fetchall()

            trade['requested_cards'] = [dict(i) for i in reqs]
            trade['offered_cards'] = [dict(i) for i in offers]

        # --- 3. SITE HEALTH METRICS ---
        normalized_finish_sql = "LOWER(REPLACE(COALESCE(i.finish, ''), '_', ' '))"
        foil_like_sql = f"{normalized_finish_sql} IN ('foil', 'etched', 'rainbow foil')"
        nonfoil_like_sql = f"{normalized_finish_sql} IN ('nonfoil', 'normal', '')"

        zero_value_count = _fetch_scalar(manager, f'''
            SELECT COUNT(i.instance_id)
            FROM inventory i
            LEFT JOIN card_printings cp ON i.scryfall_id = cp.scryfall_id
            WHERE ({foil_like_sql} AND COALESCE(cp.current_price_foil, 0) = 0)
               OR ({nonfoil_like_sql} AND COALESCE(cp.current_price, 0) = 0)
               OR NOT ({foil_like_sql} OR {nonfoil_like_sql})
        ''')

        unassigned_cards = _fetch_scalar(manager, '''
            SELECT COUNT(*)
            FROM inventory
            WHERE location_id IS NULL OR location_id = ''
        ''')

        collection_health = {
            "total_cards": total_cards,
            "unique_cards": unique_cards,
            "tradeable_cards": _fetch_scalar(manager, "SELECT COUNT(*) FROM inventory WHERE is_tradeable = 1"),
            "surplus_cards": _fetch_scalar(manager, "SELECT COUNT(*) FROM inventory WHERE is_surplus = 1"),
            "cards_in_decks": _fetch_scalar(manager, "SELECT COUNT(*) FROM inventory WHERE in_deck = 1"),
            "wishlist_cards": _fetch_scalar(manager, "SELECT COUNT(*) FROM wishlist"),
            "decklists": _fetch_scalar(manager, "SELECT COUNT(*) FROM edh_decks"),
        }

        finish_breakdown = _fetch_dicts(manager, '''
            SELECT
                COALESCE(NULLIF(TRIM(finish), ''), 'blank') AS finish,
                COUNT(*) AS count
            FROM inventory
            GROUP BY COALESCE(NULLIF(TRIM(finish), ''), 'blank')
            ORDER BY count DESC, finish ASC
        ''')

        data_integrity = {
            "missing_value_count": zero_value_count,
            "unassigned_cards": unassigned_cards,
            "orphan_inventory": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM inventory i
                LEFT JOIN card_printings cp ON i.scryfall_id = cp.scryfall_id
                WHERE cp.scryfall_id IS NULL
            '''),
            "orphan_printings": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM card_printings cp
                LEFT JOIN card_definitions cd ON cp.oracle_id = cd.oracle_id
                WHERE cd.oracle_id IS NULL
            '''),
            "orphan_wishlist": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM wishlist w
                LEFT JOIN card_printings cp ON w.scryfall_id = cp.scryfall_id
                WHERE cp.scryfall_id IS NULL
            '''),
            "orphan_deck_cards": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM edh_deck_cards edc
                LEFT JOIN card_printings cp ON edc.scryfall_id = cp.scryfall_id
                WHERE cp.scryfall_id IS NULL
            '''),
            "unexpected_finish": _fetch_scalar(manager, f'''
                SELECT COUNT(*)
                FROM inventory i
                WHERE NOT ({foil_like_sql} OR {nonfoil_like_sql})
            '''),
            "cards_without_images": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM card_printings
                WHERE image_url IS NULL OR TRIM(image_url) = ''
            '''),
        }

        price_health = _fetch_dict(manager, '''
            SELECT
                COUNT(*) AS price_history_rows,
                COUNT(DISTINCT scryfall_id) AS cards_with_history,
                COUNT(DISTINCT scraped_at) AS snapshot_dates,
                MIN(scraped_at) AS oldest_snapshot,
                MAX(scraped_at) AS newest_snapshot
            FROM price_history
        ''')
        price_health.update({
            "all_printings_missing_nonfoil_price": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM card_printings
                WHERE current_price IS NULL OR current_price = 0
            '''),
            "all_printings_missing_foil_price": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM card_printings
                WHERE current_price_foil IS NULL OR current_price_foil = 0
            '''),

            "owned_nonfoil_missing_current_price": _fetch_scalar(manager, f'''
                SELECT COUNT(DISTINCT i.scryfall_id)
                FROM inventory i
                JOIN card_printings cp ON i.scryfall_id = cp.scryfall_id
                WHERE ({nonfoil_like_sql})
                AND COALESCE(cp.current_price, 0) = 0
            '''),

            "owned_foil_like_missing_current_price": _fetch_scalar(manager, f'''
                SELECT COUNT(DISTINCT i.scryfall_id)
                FROM inventory i
                JOIN card_printings cp ON i.scryfall_id = cp.scryfall_id
                WHERE ({foil_like_sql})
                AND COALESCE(cp.current_price_foil, 0) = 0
            '''),

            "owned_printings_with_any_current_price": _fetch_scalar(manager, f'''
                SELECT COUNT(DISTINCT i.scryfall_id)
                FROM inventory i
                JOIN card_printings cp ON i.scryfall_id = cp.scryfall_id
                WHERE
                    (({nonfoil_like_sql}) AND COALESCE(cp.current_price, 0) > 0)
                    OR
                    (({foil_like_sql}) AND COALESCE(cp.current_price_foil, 0) > 0)
            '''),
            "owned_cards_with_two_snapshots": _fetch_scalar(manager, '''
                WITH SnapshotCounts AS (
                    SELECT scryfall_id, COUNT(DISTINCT scraped_at) AS snapshots
                    FROM price_history
                    GROUP BY scryfall_id
                )
                SELECT COUNT(DISTINCT i.scryfall_id)
                FROM inventory i
                JOIN SnapshotCounts sc ON i.scryfall_id = sc.scryfall_id
                WHERE sc.snapshots >= 2
            '''),
            "owned_cards_missing_two_snapshots": _fetch_scalar(manager, '''
                WITH SnapshotCounts AS (
                    SELECT scryfall_id, COUNT(DISTINCT scraped_at) AS snapshots
                    FROM price_history
                    GROUP BY scryfall_id
                )
                SELECT COUNT(DISTINCT i.scryfall_id)
                FROM inventory i
                LEFT JOIN SnapshotCounts sc ON i.scryfall_id = sc.scryfall_id
                WHERE COALESCE(sc.snapshots, 0) < 2
            '''),
            "tcgplayer_id_missing": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM card_printings
                WHERE tcgplayer_id IS NULL AND COALESCE(tcgplayer_id_missing, 0) = 0
            '''),
            "tcgplayer_marked_missing": _fetch_scalar(manager, '''
                SELECT COUNT(*)
                FROM card_printings
                WHERE COALESCE(tcgplayer_id_missing, 0) = 1
            '''),
            "manual_price_overrides": _fetch_scalar(manager, "SELECT COUNT(*) FROM tcgplayer_price_overrides"),
        })

        source_breakdown = _fetch_dicts(manager, '''
            SELECT COALESCE(source, 'unknown') AS source, COUNT(*) AS count
            FROM price_history
            GROUP BY COALESCE(source, 'unknown')
            ORDER BY count DESC, source ASC
        ''')

        sync_health = {
            "latest": _fetch_dict(manager, '''
                SELECT timestamp, task_name, cards_updated, status, message
                FROM update_log
                ORDER BY timestamp DESC
                LIMIT 1
            '''),
            "last_success": _fetch_dict(manager, '''
                SELECT timestamp, task_name, cards_updated, status, message
                FROM update_log
                WHERE LOWER(COALESCE(status, '')) IN ('success', 'successful', 'ok', 'completed')
                ORDER BY timestamp DESC
                LIMIT 1
            '''),
            "last_error": _fetch_dict(manager, '''
                SELECT timestamp, task_name, cards_updated, status, message
                FROM update_log
                WHERE LOWER(COALESCE(status, '')) NOT IN ('success', 'successful', 'ok', 'completed')
                ORDER BY timestamp DESC
                LIMIT 1
            '''),
            "recent_logs": _fetch_dicts(manager, '''
                SELECT timestamp, task_name, cards_updated, status, message
                FROM update_log
                ORDER BY timestamp DESC
                LIMIT 8
            '''),
        }

        trade_health = {
            "pending": len(pending_trades),
            "completed": _fetch_scalar(manager, "SELECT COUNT(*) FROM trades WHERE status = 'Completed'"),
            "declined": _fetch_scalar(manager, "SELECT COUNT(*) FROM trades WHERE status = 'Declined'"),
            "empty_outbound": _fetch_scalar(manager, '''
                SELECT COUNT(*) FROM (
                    SELECT t.trade_id
                    FROM trades t
                    LEFT JOIN trade_outbound_items toi ON t.trade_id = toi.trade_id
                    WHERE t.status = 'Pending'
                    GROUP BY t.trade_id
                    HAVING COUNT(toi.item_id) = 0
                )
            '''),
            "empty_inbound": _fetch_scalar(manager, '''
                SELECT COUNT(*) FROM (
                    SELECT t.trade_id
                    FROM trades t
                    LEFT JOIN trade_inbound_items tii ON t.trade_id = tii.trade_id
                    WHERE t.status = 'Pending'
                    GROUP BY t.trade_id
                    HAVING COUNT(tii.id) = 0
                )
            '''),
        }

        db_path = os.environ.get('DB_PATH')
        db_size_mb = _file_size_mb(db_path)
        infrastructure_health = {
            "database_status": "Connected",
            "db_path_known": bool(db_path),
            "db_size_mb": db_size_mb,
            "wal_size_mb": _file_size_mb(f"{db_path}-wal") if db_path else "Unknown",
            "server_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "debug_mode": os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true', 'yes', 'on'),
        }

        latest_status = (sync_health.get("latest") or {}).get("status", "")
        latest_failed = bool(sync_health.get("latest")) and latest_status.lower() not in ('success', 'successful', 'ok', 'completed')

        attention_items = []
        _add_attention(attention_items, "critical", "Latest sync failed", 1 if latest_failed else 0, (sync_health.get("latest") or {}).get("message"))
        _add_attention(attention_items, "warning", "Owned cards missing two price snapshots", price_health.get("owned_cards_missing_two_snapshots"), "Market movement needs at least two dated snapshots.", "/market/dashboard")
        _add_attention(attention_items, "warning", "Cards missing usable values", data_integrity["missing_value_count"], "Includes missing prices and unexpected finish values.", "/inventory?q=usd%3D0")
        _add_attention(attention_items, "warning", "Unassigned inventory rows", data_integrity["unassigned_cards"], "Cards with no valid location.", "/inventory?location=unassigned")
        _add_attention(attention_items, "critical", "Inventory rows missing card_printings", data_integrity["orphan_inventory"], "These can break joins and card displays.")
        _add_attention(attention_items, "critical", "Printings missing card_definitions", data_integrity["orphan_printings"], "These can break names, type lines, and collection pages.")
        _add_attention(attention_items, "warning", "Unexpected finish values", data_integrity["unexpected_finish"], "Review finish normalization before pricing logic relies on it.")
        _add_attention(attention_items, "warning", "Card printings without images", data_integrity["cards_without_images"], "May show broken or blank card art.")
        _add_attention(attention_items, "info", "Pending trade requests", len(pending_trades), "Trade queue needs review.")

        snapshot_path = resolve_local_price_snapshot_path(refresh_if_due=False)
        snapshot_present = bool(
            snapshot_path
            and os.path.exists(snapshot_path)
            and os.path.getsize(snapshot_path) > 0
        )

        snapshot_price_date = None
        snapshot_captured_at = "Unknown"
        snapshot_age_days = None

        if snapshot_present:
            snapshot_price_date = get_price_date_for_snapshot(snapshot_path)

            try:
                modified = datetime.datetime.fromtimestamp(os.path.getmtime(snapshot_path))
                snapshot_captured_at = modified.isoformat(timespec="seconds")
            except Exception:
                snapshot_captured_at = "Unknown"

            try:
                price_date = datetime.datetime.strptime(snapshot_price_date[:10], "%Y-%m-%d").date()
                snapshot_age_days = (datetime.datetime.utcnow().date() - price_date).days
            except Exception:
                snapshot_age_days = None

        tcgcsv_snapshot_health = {
            "exists": snapshot_present,
            "last_updated": snapshot_price_date or "Never",
            "captured_at": snapshot_captured_at,
            "age_days": snapshot_age_days,
            "path": snapshot_path,
        }

        if not snapshot_present:
            _add_attention(
                attention_items, "critical",
                "No local TCGCSV price snapshot", 1,
            )
        elif snapshot_age_days is not None and snapshot_age_days > 1:
            _add_attention(
                attention_items, "warning",
                "Local TCGCSV snapshot is stale", snapshot_age_days,
                f"Last captured {snapshot_age_days} day(s) ago.",
            )

    except Exception as e:
        tcgcsv_snapshot_health = {"exists": False, "last_updated": "Unknown", "captured_at": "Unknown", "age_days": None}
        flash(f"Error loading dashboard data: {e}", "error")
        collection_health = {}
        finish_breakdown = []
        data_integrity = {}
        price_health = {}
        source_breakdown = []
        sync_health = {"latest": {}, "last_success": {}, "last_error": {}, "recent_logs": []}
        trade_health = {}
        infrastructure_health = {"database_status": "Error", "db_size_mb": db_size_mb}
        attention_items = [{"severity": "critical", "label": "Dashboard failed to load fully", "count": 1, "detail": str(e), "href": None}]
    finally:
        manager.close()

    return render_template('admin_dashboard.html',
                           total_cards=total_cards,
                           unique_cards=unique_cards,
                           change=[growth, fall],
                           active_trades=active_trades,
                           zero_value_count=zero_value_count,
                           unassigned_cards=unassigned_cards,
                           pending_trades=pending_trades,
                           db_size_mb=db_size_mb,
                           trades=trades,
                           collection_health=collection_health,
                           finish_breakdown=finish_breakdown,
                           data_integrity=data_integrity,
                           price_health=price_health,
                           source_breakdown=source_breakdown,
                           sync_health=sync_health,
                           trade_health=trade_health,
                           infrastructure_health=infrastructure_health,
                           tcgcsv_snapshot_health=tcgcsv_snapshot_health,
                           attention_items=attention_items)


@admin_bp.route('/admin/planeswalkers/update', methods=['POST'])
@login_required
@admin_required
def update_planeswalker_tracker():
    manager = get_db()
    try:
        result = add_new_planeswalkers_to_tracker(manager)
        added_count = result["added_count"]
        image_failures = result["image_failures"]

        if added_count:
            message = f"Added {added_count} new planeswalker(s) from Scryfall."
            category = "success"
        else:
            message = (
                f"Scryfall check complete ({result['scanned_count']} planeswalkers checked). "
                "No new planeswalkers need tracking."
            )
            category = "info"

        if image_failures:
            message += f" Images could not be saved for {len(image_failures)} card(s)."
            category = "warning"

        flash(message, category)
    except Exception as error:
        manager.conn.rollback()
        flash(f"Planeswalker update failed: {error}", "error")
    return redirect(url_for("admin.admin"))

@admin_bp.route('/api/manage_trade', methods=['POST'])
@login_required
@admin_required
def manage_trade():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'error': 'Expected a JSON object.'}), 400
    trade_id = data.get('trade_id')
    action = data.get('action')
    if not isinstance(trade_id, str) or not trade_id or action not in ('accept', 'decline'):
        return jsonify({'success': False, 'error': 'Invalid request parameters.'}), 400

    manager = get_db()
    try:
        # Serialize stock validation and resolution, including concurrent accepts.
        manager.cursor.execute('BEGIN IMMEDIATE')
        trade = manager.cursor.execute('SELECT status FROM trades WHERE trade_id = ?', (trade_id,)).fetchone()
        if trade is None:
            return jsonify({'success': False, 'error': 'Trade not found.'}), 404
        if trade['status'] != 'Pending':
            return jsonify({'success': False, 'error': 'Trade has already been resolved.'}), 409

        if action == 'accept':
            inbound = manager.cursor.execute('SELECT scryfall_id, finish, quantity FROM trade_inbound_items WHERE trade_id = ?', (trade_id,)).fetchall()
            outbound = manager.cursor.execute('SELECT scryfall_id, finish, quantity FROM trade_outbound_items WHERE trade_id = ?', (trade_id,)).fetchall()
            if not inbound and not outbound:
                return jsonify({'success': False, 'error': 'Trade has no items.'}), 409
            for item in list(inbound) + list(outbound):
                if type(item['quantity']) is not int or item['quantity'] <= 0 or item['finish'] not in ('nonfoil', 'foil', 'etched', 'etched foil', 'rainbow foil', 'surge foil', 'galaxy foil', 'textured foil', 'double rainbow foil'):
                    return jsonify({'success': False, 'error': 'Trade contains invalid items.'}), 409
                if manager.cursor.execute('SELECT 1 FROM card_printings WHERE scryfall_id = ?', (item['scryfall_id'],)).fetchone() is None:
                    return jsonify({'success': False, 'error': 'Trade contains an unknown card.'}), 409

            # Aggregate duplicate lines before checking stock.
            requested = {}
            for item in outbound:
                key = (item['scryfall_id'], item['finish'])
                requested[key] = requested.get(key, 0) + item['quantity']
            selected = []
            for (card_id, finish), quantity in requested.items():
                copies = manager.cursor.execute('''
                    SELECT instance_id FROM inventory
                    WHERE scryfall_id = ? AND finish = ? AND is_tradeable = 1
                      AND COALESCE(in_deck, 0) = 0 AND deck_id IS NULL
                    ORDER BY instance_id LIMIT ?
                ''', (card_id, finish, quantity)).fetchall()
                if len(copies) != quantity:
                    return jsonify({'success': False, 'error': 'Not enough available outgoing copies.'}), 409
                selected.extend((row['instance_id'],) for row in copies)

            # Location 1 is the initialized Unsorted Box, including new installs.
            manager.cursor.execute("INSERT OR IGNORE INTO locations (location_id, name, description) VALUES (1, 'Unsorted Box', 'Cards waiting to be filed')")
            manager.cursor.executemany('DELETE FROM inventory WHERE instance_id = ?', selected)
            for item in inbound:
                manager.cursor.executemany(
                    "INSERT INTO inventory (scryfall_id, finish, condition, location_id, is_tradeable, added) VALUES (?, ?, 'NM', 1, 0, ?)",
                    [(item['scryfall_id'], item['finish'], datetime.datetime.now().isoformat()) for _ in range(item['quantity'])],
                )

        status = 'Completed' if action == 'accept' else 'Declined'
        manager.cursor.execute('UPDATE trades SET status = ? WHERE trade_id = ?', (status, trade_id))
        manager.commit()
        return jsonify({'success': True, 'action': action})
    except Exception as e:
        manager.conn.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500
    finally:
        # Closing rolls back every early return above and releases the write lock.
        manager.close()

@admin_bp.route('/search_api', methods=['GET'])
def search_api():
     return render_template('search_api.html')
 
@admin_bp.route('/settings_api', methods=['GET'])
def settings_api():
     return render_template('settings_menu_api.html')
 
@admin_bp.route('/add/wishlist', methods=['GET', 'POST'])
@login_required
@admin_required
def wishlist_add():
    manager = get_db()
    fetcher = ScryfallFetcher.ScryfallFetcher(manager, setting=1)

    query = '''
        SELECT 
            w.wish_id, 
            cd.name, 
            cp.set_code, 
            cp.collector_number,
            w.added, 
            w.finish,

            ph.price_usd AS nonfoil, 
            ph.price_foil AS foil,

            cp.current_price AS current_nonfoil,
            cp.current_price_foil AS current_foil

        FROM wishlist w
        JOIN card_printings cp
            ON w.scryfall_id = cp.scryfall_id
        JOIN card_definitions cd
            ON cp.oracle_id = cd.oracle_id

        LEFT JOIN price_history ph
            ON ph.scryfall_id = cp.scryfall_id
        AND ph.scraped_at = (
                SELECT MAX(ph2.scraped_at)
                FROM price_history ph2
                WHERE ph2.scryfall_id = cp.scryfall_id
        )

        ORDER BY w.added DESC
    '''
    
   
    if request.method == 'POST':            
        sc = request.form["set_code"]
        cn = request.form['collector_number']
        foil = True if request.form.get('is_foil') == "yes" else False
        try:              
            # print(f"DEBUG: {sc}-{cn}:{card_info}")
                        
            card_id = fetcher.fetch_and_add(sc, cn)
            
            if card_id:
                manager.cursor.execute("INSERT INTO wishlist (scryfall_id, finish, added) VALUES (?, ?, ?)", 
                                        (card_id, 
                                        "foil" if foil else "nonfoil", 
                                        datetime.datetime.now()
                                        ))
                manager.commit()
        except Exception as e:
            print(f"Invalid Card Entry: {e}")
        finally:
            # Always ensure the connection is closed before leaving the POST block
            manager.close()
            return redirect(url_for('.wishlist_add'))
        
    # Use manager.conn.execute to fetch the rows
    cards = manager.cursor.execute(query).fetchall()
    
    # Close the connection after we have our data
    manager.close()
    
    return render_template('/wishlist_adder.html', cards=cards,)

@admin_bp.route('/delete_wish/<int:wish_id>', methods=['POST'])
@login_required
@admin_required
def delete_wish(wish_id):
    manager = get_db()
    return_to = request.form.get('return_to')
    try:
       
        manager.cursor.execute("DELETE FROM wishlist WHERE wish_id = ?", (wish_id,))
        
        manager.commit()
            
    except Exception as e:
        print(f"Error deleting card or cleaning up set: {e}")
    finally:
        manager.close()

    # Only allow known local destinations; forms elsewhere keep the legacy
    # admin wishlist destination when no return target is supplied.
    if return_to == url_for('trade_binder.wishlist'):
        return redirect(return_to)
    return redirect(url_for('.wishlist_add'))
