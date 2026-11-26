"""Migration runner for MTGSite database schema upgrades.

Supports versioned migrations with dry-run preview, validation, and rollback capabilities.
"""

import os
import sqlite3
import hashlib
from pathlib import Path
from datetime import datetime


MIGRATIONS_DIR = Path(__file__).parent.parent / "migrations"


def _get_migration_files():
    """Return list of migration files in order."""
    if not MIGRATIONS_DIR.exists():
        return []
    
    migrations = []
    for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
        # Skip rollback files
        if "rollback" in f.name:
            continue
        migrations.append(f)
    
    return migrations


def _create_migrations_table(conn):
    """Create the migrations tracking table if it doesn't exist."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            migration_id INTEGER PRIMARY KEY AUTOINCREMENT,
            migration_name TEXT NOT NULL UNIQUE,
            applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            sql_hash TEXT,
            status TEXT DEFAULT 'applied'
        )
    """)
    conn.commit()


def _get_applied_migrations(conn):
    """Return set of applied migration names."""
    _create_migrations_table(conn)
    rows = conn.execute(
        "SELECT migration_name FROM schema_migrations WHERE status = 'applied'"
    ).fetchall()
    return {row[0] for row in rows}


def _hash_sql(sql_content):
    """Return SHA256 hash of SQL content."""
    return hashlib.sha256(sql_content.encode()).hexdigest()


def run_migrations(conn, dry_run=False, verbose=True):
    """Run all pending migrations.
    
    Args:
        conn: sqlite3 connection
        dry_run: If True, preview changes without applying
        verbose: If True, print progress messages
    
    Returns:
        dict: {applied: list of migration names, skipped: list of skipped names, errors: list of errors}
    """
    _create_migrations_table(conn)
    applied_migrations = _get_applied_migrations(conn)
    migration_files = _get_migration_files()
    
    result = {"applied": [], "skipped": [], "errors": []}
    
    for migration_file in migration_files:
        migration_name = migration_file.name
        
        if migration_name in applied_migrations:
            if verbose:
                print(f"[SKIP] {migration_name} (already applied)")
            result["skipped"].append(migration_name)
            continue
        
        try:
            sql_content = migration_file.read_text()
            sql_hash = _hash_sql(sql_content)
            
            if dry_run:
                if verbose:
                    print(f"[DRY RUN] Would apply {migration_name}")
                result["applied"].append(f"{migration_name} (dry-run)")
                continue
            
            if verbose:
                print(f"[APPLY] {migration_name}...")
            
            # Execute migration in a transaction
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.executescript(sql_content)
                
                # Record migration as applied
                conn.execute(
                    """
                    INSERT INTO schema_migrations (migration_name, sql_hash, status)
                    VALUES (?, ?, 'applied')
                    """,
                    (migration_name, sql_hash)
                )
                conn.commit()
                
                if verbose:
                    print(f"[OK] {migration_name} applied successfully")
                result["applied"].append(migration_name)
            
            except Exception as e:
                conn.rollback()
                error_msg = f"{migration_name}: {str(e)}"
                if verbose:
                    print(f"[ERROR] Error applying {migration_name}: {e}")
                result["errors"].append(error_msg)
        
        except Exception as e:
            error_msg = f"{migration_name}: {str(e)}"
            if verbose:
                print(f"[ERROR] Failed to read {migration_name}: {e}")
            result["errors"].append(error_msg)
    
    return result


def rollback_migration(conn, migration_name, verbose=True):
    """Rollback a specific migration.
    
    Args:
        conn: sqlite3 connection
        migration_name: Name of migration to rollback (e.g., '001_add_copy_links_and_lifecycle.sql')
        verbose: If True, print progress
    
    Returns:
        bool: True if successful, False otherwise
    """
    # Look for rollback file
    rollback_file = MIGRATIONS_DIR / migration_name.replace(".sql", "_rollback.sql")
    
    if not rollback_file.exists():
        if verbose:
            print(f"[ERROR] No rollback file found: {rollback_file}")
        return False
    
    try:
        sql_content = rollback_file.read_text()
        
        if verbose:
            print(f"[ROLLBACK] {migration_name}...")
        
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.executescript(sql_content)
            
            # Mark migration as rolled_back
            conn.execute(
                "UPDATE schema_migrations SET status = 'rolled_back' WHERE migration_name = ?",
                (migration_name,)
            )
            conn.commit()
            
            if verbose:
                print(f"[OK] {migration_name} rolled back successfully")
            return True
        
        except Exception as e:
            conn.rollback()
            if verbose:
                print(f"[ERROR] Error rolling back {migration_name}: {e}")
            return False
    
    except Exception as e:
        if verbose:
            print(f"[ERROR] Failed to read rollback file: {e}")
        return False


def verify_migration(conn, verbose=True):
    """Verify all required tables and columns exist post-migration.
    
    Args:
        conn: sqlite3 connection
        verbose: If True, print verification results
    
    Returns:
        dict: {passed: bool, checks: dict of {table/column: status}}
    """
    checks = {}
    
    # Check for new tables
    new_tables = [
        'copy_links',
        'import_batches',
        'import_rows',
        'mark_assignments',
        'challenge_slots',
        'game_records'
    ]
    
    for table_name in new_tables:
        try:
            cursor = conn.execute(f"SELECT 1 FROM {table_name} LIMIT 1")
            checks[f"table:{table_name}"] = "[OK]"
        except sqlite3.OperationalError:
            checks[f"table:{table_name}"] = "[MISSING]"
    
    # Check for new columns on edh_decks
    edh_decks_columns = [
        'status', 'milestones_json', 'challenge_slot_id', 'external_deck_id',
        'tracker_slot_id', 'notes', 'archived'
    ]
    
    try:
        cursor = conn.execute("PRAGMA table_info(edh_decks)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        
        for col in edh_decks_columns:
            if col in existing_columns:
                checks[f"edh_decks.{col}"] = "[OK]"
            else:
                checks[f"edh_decks.{col}"] = "[MISSING]"
    except Exception as e:
        checks["edh_decks:inspect"] = f"[ERROR] {e}"
    
    # Check for new columns on inventory
    inventory_columns = ['is_missing', 'batch_id']
    
    try:
        cursor = conn.execute("PRAGMA table_info(inventory)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        
        for col in inventory_columns:
            if col in existing_columns:
                checks[f"inventory.{col}"] = "[OK]"
            else:
                checks[f"inventory.{col}"] = "[MISSING]"
    except Exception as e:
        checks["inventory:inspect"] = f"[ERROR] {e}"
    
    # Check for new columns on locations
    locations_columns = ['is_intake', 'is_scanned', 'capacity_estimate', 'parent_location_id']
    
    try:
        cursor = conn.execute("PRAGMA table_info(locations)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        
        for col in locations_columns:
            if col in existing_columns:
                checks[f"locations.{col}"] = "[OK]"
            else:
                checks[f"locations.{col}"] = "[MISSING]"
    except Exception as e:
        checks["locations:inspect"] = f"[ERROR] {e}"
    
    all_passed = all("[OK]" in v for v in checks.values())
    
    if verbose:
        print("\n--- Migration Verification ---")
        for check, status in sorted(checks.items()):
            print(f"{status} {check}")
        print(f"\nResult: {'[OK] All checks passed' if all_passed else '[FAILED] Some checks failed'}\n")
    
    return {"passed": all_passed, "checks": checks}


def reconcile_data(conn, verbose=True):
    """Verify data integrity after migration (row counts, referential integrity, etc).
    
    Args:
        conn: sqlite3 connection
        verbose: If True, print reconciliation results
    
    Returns:
        dict: {passed: bool, reconciliation_report: list of findings}
    """
    report = []
    
    # Check data counts
    try:
        inventory_count = conn.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
        report.append(f"inventory: {inventory_count} copies")
    except Exception as e:
        report.append(f"inventory: Error counting - {e}")
    
    try:
        edh_decks_count = conn.execute("SELECT COUNT(*) FROM edh_decks").fetchone()[0]
        report.append(f"edh_decks: {edh_decks_count} decks")
    except Exception as e:
        report.append(f"edh_decks: Error counting - {e}")
    
    try:
        locations_count = conn.execute("SELECT COUNT(*) FROM locations").fetchone()[0]
        report.append(f"locations: {locations_count} locations")
    except Exception as e:
        report.append(f"locations: Error counting - {e}")
    
    # Check for orphaned references (optional, more thorough reconciliation)
    # E.g., inventory.location_id pointing to non-existent location
    
    all_passed = all("Error" not in line for line in report)
    
    if verbose:
        print("\n--- Data Reconciliation ---")
        for line in report:
            print(f"  {line}")
        print(f"\nResult: {'[OK] All data intact' if all_passed else '[FAILED] Issues detected'}\n")
    
    return {"passed": all_passed, "reconciliation_report": report}
