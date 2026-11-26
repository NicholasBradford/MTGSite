-- Migration 002: Add deck metadata columns for editable deck information
-- Purpose: Enable users to edit and track deck description, status, and play history
-- Date: November 25, 2026
-- Reversible: Yes

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- Add metadata columns to edh_decks table if they don't already exist
-- These columns allow users to edit deck info through the web UI

ALTER TABLE edh_decks ADD COLUMN description TEXT DEFAULT '';
ALTER TABLE edh_decks ADD COLUMN deck_status TEXT DEFAULT 'active' CHECK(deck_status IN ('active', 'retired', 'testing', 'paused'));
ALTER TABLE edh_decks ADD COLUMN last_played TIMESTAMP;

-- Create index for faster lookups of deck status
CREATE INDEX IF NOT EXISTS idx_edh_decks_status ON edh_decks(deck_status);
CREATE INDEX IF NOT EXISTS idx_edh_decks_last_played ON edh_decks(last_played);

PRAGMA foreign_keys = ON;
