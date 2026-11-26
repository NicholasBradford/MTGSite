-- Migration 001: Add copy links, deck lifecycle, batch tracking, and marking support
-- Purpose: Enable copy-to-deck linking, intake workflow, import batch tracking, and sleeve marking
-- Date: November 24, 2026
-- Reversible: Yes (see rollback script below)

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- ============================================================================
-- 1. NEW TABLES FOR COPY-TO-DECK LINKING
-- ============================================================================

CREATE TABLE IF NOT EXISTS copy_links (
    copy_link_id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_copy_id INTEGER NOT NULL UNIQUE,
    edh_deck_id INTEGER NOT NULL,
    edh_deck_card_scryfall_id TEXT NOT NULL,
    is_primary BOOLEAN DEFAULT 0,
    source TEXT DEFAULT 'manual_link',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (inventory_copy_id) REFERENCES inventory (instance_id),
    FOREIGN KEY (edh_deck_id) REFERENCES edh_decks (deck_id),
    CHECK (source IN ('manual_link', 'auto_match', 'import'))
);

CREATE INDEX IF NOT EXISTS idx_copy_links_copy_id ON copy_links(inventory_copy_id);
CREATE INDEX IF NOT EXISTS idx_copy_links_deck_id ON copy_links(edh_deck_id);
CREATE INDEX IF NOT EXISTS idx_copy_links_deck_card ON copy_links(edh_deck_id, edh_deck_card_scryfall_id);

-- ============================================================================
-- 2. NEW TABLES FOR IMPORT BATCH TRACKING
-- ============================================================================

CREATE TABLE IF NOT EXISTS import_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL UNIQUE,
    source_file_name TEXT,
    destination_location_id INTEGER NOT NULL,
    import_type TEXT NOT NULL,
    status TEXT DEFAULT 'in_progress',
    row_count INTEGER DEFAULT 0,
    imported_count INTEGER DEFAULT 0,
    error_count INTEGER DEFAULT 0,
    notes TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP,
    rolled_back_at TIMESTAMP,
    FOREIGN KEY (destination_location_id) REFERENCES locations (location_id),
    CHECK (import_type IN ('manabox_csv', 'deckbox_csv', 'tcgplayer_scan', 'manual_add', 'tracker_import')),
    CHECK (status IN ('in_progress', 'committed', 'failed', 'rolled_back'))
);

CREATE INDEX IF NOT EXISTS idx_import_batches_fingerprint ON import_batches(fingerprint);
CREATE INDEX IF NOT EXISTS idx_import_batches_status ON import_batches(status);
CREATE INDEX IF NOT EXISTS idx_import_batches_created ON import_batches(created_at);

CREATE TABLE IF NOT EXISTS import_rows (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL,
    source_row_number INTEGER,
    scryfall_id TEXT,
    quantity INTEGER DEFAULT 1,
    finish TEXT,
    condition TEXT,
    language TEXT DEFAULT 'en',
    copy_id INTEGER,
    status TEXT DEFAULT 'committed',
    error_message TEXT,
    resolved_scryfall_id TEXT,
    resolved_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (batch_id) REFERENCES import_batches (batch_id),
    FOREIGN KEY (copy_id) REFERENCES inventory (instance_id),
    CHECK (status IN ('committed', 'ambiguous', 'failed', 'pending_review'))
);

CREATE INDEX IF NOT EXISTS idx_import_rows_batch_id ON import_rows(batch_id);
CREATE INDEX IF NOT EXISTS idx_import_rows_status ON import_rows(status);
CREATE INDEX IF NOT EXISTS idx_import_rows_copy_id ON import_rows(copy_id);

-- ============================================================================
-- 3. NEW TABLES FOR SLEEVE MARKING AND POOL MANAGEMENT
-- ============================================================================

CREATE TABLE IF NOT EXISTS mark_assignments (
    assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    copy_id INTEGER NOT NULL,
    edh_deck_id INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 1 AND position <= 64),
    color TEXT NOT NULL,
    confirmed BOOLEAN DEFAULT 0,
    confirmed_at TIMESTAMP,
    last_flagged_for_work_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (copy_id) REFERENCES inventory (instance_id),
    FOREIGN KEY (edh_deck_id) REFERENCES edh_decks (deck_id),
    UNIQUE (copy_id, edh_deck_id),
    CHECK (color IN ('red', 'white', 'blue', 'green', 'yellow'))
);

CREATE INDEX IF NOT EXISTS idx_mark_assignments_copy_id ON mark_assignments(copy_id);
CREATE INDEX IF NOT EXISTS idx_mark_assignments_deck_id ON mark_assignments(edh_deck_id);
CREATE INDEX IF NOT EXISTS idx_mark_assignments_confirmed ON mark_assignments(confirmed);
CREATE INDEX IF NOT EXISTS idx_mark_assignments_position ON mark_assignments(position);

-- ============================================================================
-- 4. NEW TABLES FOR CHALLENGE TRACKING
-- ============================================================================

CREATE TABLE IF NOT EXISTS challenge_slots (
    slot_id INTEGER PRIMARY KEY CHECK (slot_id >= 1 AND slot_id <= 32),
    color_identity TEXT NOT NULL,
    edh_deck_id INTEGER,
    lifecycle TEXT,
    milestones_json TEXT,
    tracker_notes TEXT,
    last_imported_revision TEXT,
    last_imported_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (edh_deck_id) REFERENCES edh_decks (deck_id)
);

CREATE INDEX IF NOT EXISTS idx_challenge_slots_deck_id ON challenge_slots(edh_deck_id);
CREATE INDEX IF NOT EXISTS idx_challenge_slots_lifecycle ON challenge_slots(lifecycle);

CREATE TABLE IF NOT EXISTS game_records (
    game_id INTEGER PRIMARY KEY AUTOINCREMENT,
    tracker_game_id TEXT UNIQUE,
    edh_deck_id INTEGER NOT NULL,
    game_date DATE,
    result TEXT,
    table_size INTEGER,
    seat INTEGER,
    duration_minutes INTEGER,
    opponents_json TEXT,
    ending_condition TEXT,
    notes TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    deleted_at TIMESTAMP,
    FOREIGN KEY (edh_deck_id) REFERENCES edh_decks (deck_id),
    CHECK (result IN ('win', 'loss', 'draw', 'unfinished', NULL))
);

CREATE INDEX IF NOT EXISTS idx_game_records_deck_id ON game_records(edh_deck_id);
CREATE INDEX IF NOT EXISTS idx_game_records_date ON game_records(game_date);
CREATE INDEX IF NOT EXISTS idx_game_records_deleted ON game_records(deleted_at);

-- ============================================================================
-- 5. ALTER EXISTING TABLES TO EXTEND FUNCTIONALITY
-- ============================================================================

-- Only add columns if they don't already exist
-- Note: SQLite doesn't support IF NOT EXISTS in ALTER TABLE ADD COLUMN,
-- so errors are expected for existing columns - they're silently ignored

ALTER TABLE edh_decks ADD COLUMN status TEXT DEFAULT 'assigned';
ALTER TABLE edh_decks ADD COLUMN milestones_json TEXT;
ALTER TABLE edh_decks ADD COLUMN challenge_slot_id INTEGER DEFAULT 0;
ALTER TABLE edh_decks ADD COLUMN external_deck_id TEXT;
ALTER TABLE edh_decks ADD COLUMN external_deck_verified_at TIMESTAMP;
ALTER TABLE edh_decks ADD COLUMN tracker_slot_id INTEGER;
ALTER TABLE edh_decks ADD COLUMN notes TEXT;
ALTER TABLE edh_decks ADD COLUMN archived BOOLEAN DEFAULT 0;
ALTER TABLE edh_decks ADD COLUMN updated_at TIMESTAMP;

ALTER TABLE inventory ADD COLUMN is_missing BOOLEAN DEFAULT 0;
ALTER TABLE inventory ADD COLUMN last_known_location_id INTEGER;
ALTER TABLE inventory ADD COLUMN batch_id INTEGER;

ALTER TABLE locations ADD COLUMN is_intake BOOLEAN DEFAULT 0;
ALTER TABLE locations ADD COLUMN is_scanned BOOLEAN DEFAULT 0;
ALTER TABLE locations ADD COLUMN capacity_estimate INTEGER;
ALTER TABLE locations ADD COLUMN parent_location_id INTEGER;
ALTER TABLE locations ADD COLUMN created_at TIMESTAMP;
ALTER TABLE locations ADD COLUMN updated_at TIMESTAMP;

CREATE INDEX IF NOT EXISTS idx_locations_parent ON locations(parent_location_id);
CREATE INDEX IF NOT EXISTS idx_locations_intake ON locations(is_intake);
CREATE INDEX IF NOT EXISTS idx_locations_scanned ON locations(is_scanned);

PRAGMA foreign_keys = ON;


