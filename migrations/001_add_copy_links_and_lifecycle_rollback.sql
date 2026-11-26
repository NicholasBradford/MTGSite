-- Rollback for Migration 001: Remove copy links, batch tracking, and other new tables
-- Use only if migration 001 must be undone
-- WARNING: This will drop tables and remove columns. Backup first.

PRAGMA foreign_keys = ON;

-- Drop new tables (in reverse order of creation)
DROP TABLE IF EXISTS game_records;
DROP TABLE IF EXISTS challenge_slots;
DROP TABLE IF EXISTS mark_assignments;
DROP TABLE IF EXISTS import_rows;
DROP TABLE IF EXISTS import_batches;
DROP TABLE IF EXISTS copy_links;

-- Remove columns from edh_decks
ALTER TABLE edh_decks DROP COLUMN IF EXISTS status;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS milestones_json;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS challenge_slot_id;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS external_deck_id;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS external_deck_verified_at;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS tracker_slot_id;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS notes;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS archived;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS created_at;
ALTER TABLE edh_decks DROP COLUMN IF EXISTS updated_at;

-- Remove columns from inventory
ALTER TABLE inventory DROP COLUMN IF EXISTS is_missing;
ALTER TABLE inventory DROP COLUMN IF EXISTS last_known_location_id;
ALTER TABLE inventory DROP COLUMN IF EXISTS batch_id;

-- Remove columns from locations
ALTER TABLE locations DROP COLUMN IF EXISTS is_intake;
ALTER TABLE locations DROP COLUMN IF EXISTS is_scanned;
ALTER TABLE locations DROP COLUMN IF EXISTS capacity_estimate;
ALTER TABLE locations DROP COLUMN IF EXISTS parent_location_id;
ALTER TABLE locations DROP COLUMN IF EXISTS created_at;
ALTER TABLE locations DROP COLUMN IF EXISTS updated_at;

-- Drop related indexes (SQLite drops these automatically, but explicit removal is safer)
DROP INDEX IF EXISTS idx_copy_links_copy_id;
DROP INDEX IF EXISTS idx_copy_links_deck_id;
DROP INDEX IF EXISTS idx_copy_links_deck_card;
DROP INDEX IF EXISTS idx_import_batches_fingerprint;
DROP INDEX IF EXISTS idx_import_batches_status;
DROP INDEX IF EXISTS idx_import_batches_created;
DROP INDEX IF EXISTS idx_import_rows_batch_id;
DROP INDEX IF EXISTS idx_import_rows_status;
DROP INDEX IF EXISTS idx_import_rows_copy_id;
DROP INDEX IF EXISTS idx_mark_assignments_copy_id;
DROP INDEX IF EXISTS idx_mark_assignments_deck_id;
DROP INDEX IF EXISTS idx_mark_assignments_confirmed;
DROP INDEX IF EXISTS idx_mark_assignments_position;
DROP INDEX IF EXISTS idx_challenge_slots_deck_id;
DROP INDEX IF EXISTS idx_challenge_slots_lifecycle;
DROP INDEX IF EXISTS idx_game_records_deck_id;
DROP INDEX IF EXISTS idx_game_records_date;
DROP INDEX IF EXISTS idx_game_records_deleted;
DROP INDEX IF EXISTS idx_locations_parent;
DROP INDEX IF EXISTS idx_locations_intake;
DROP INDEX IF EXISTS idx_locations_scanned;

PRAGMA foreign_keys = ON;
