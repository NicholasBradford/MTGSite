"""Integration tests for Phase 3 (Copy-to-Deck Linking) and Phase 4 (Challenge Integration)."""

import json
import pytest
from db.db_manager import CardDB


class TestCopyLinking:
    """Phase 3: Copy-to-deck linking tests."""
    
    def test_deck_checklist_view_with_no_copies(self, clean_db, auth_client):
        """Verify checklist displays all deck cards with missing status."""
        db = CardDB()
        
        # Create test deck
        db.cursor.execute("""
            INSERT INTO edh_decks (deck_id, deck_name, color_identity, commander_scryfall_id)
            VALUES (1, 'Test Deck', 'RW', 'test-commander-id')
        """)
        
        # Add test card to deck
        db.cursor.execute("""
            INSERT INTO card_definitions (deck_id, scryfall_id, card_name)
            VALUES (1, 'card-123', 'Test Card')
        """)
        
        db.commit()
        db.close()
        
        # Request checklist
        response = auth_client.get('/deck/1/checklist')
        assert response.status_code == 200
        assert b'Test Card' in response.data
        assert b'Missing' in response.data
    
    def test_link_copy_to_deck(self, clean_db, auth_client, admin_client):
        """Verify linking inventory copy to deck card."""
        db = CardDB()
        
        # Setup: Create deck, card definition, and inventory copy
        db.cursor.execute("""
            INSERT INTO edh_decks (deck_id, deck_name, color_identity, commander_scryfall_id)
            VALUES (1, 'Test Deck', 'RW', 'test-commander-id')
        """)
        
        db.cursor.execute("""
            INSERT INTO card_definitions (deck_id, scryfall_id, card_name)
            VALUES (1, 'card-123', 'Test Card')
        """)
        
        db.cursor.execute("""
            INSERT INTO inventory (instance_id, scryfall_id, location_id, in_deck)
            VALUES (100, 'card-123', 1, 0)
        """)
        
        db.cursor.execute("INSERT INTO locations (location_id, name) VALUES (1, 'Test Location')")
        
        db.commit()
        db.close()
        
        # Link copy to deck
        response = admin_client.post('/deck/1/link-copy', data={
            'inventory_copy_id': 100,
            'scryfall_id': 'card-123'
        })
        
        assert response.status_code == 200
        result = json.loads(response.data)
        assert result['success'] is True
        assert result['link_id'] > 0
        
        # Verify link was created
        db = CardDB()
        link = db.cursor.execute(
            "SELECT * FROM copy_links WHERE copy_link_id = ?",
            (result['link_id'],)
        ).fetchone()
        assert link is not None
        db.close()
    
    def test_unlink_copy_from_deck(self, clean_db, auth_client, admin_client):
        """Verify unlinking removes link and marks copy as available."""
        db = CardDB()
        
        # Setup: Create linked copy
        db.cursor.execute("""
            INSERT INTO edh_decks (deck_id, deck_name, color_identity, commander_scryfall_id)
            VALUES (1, 'Test Deck', 'RW', 'test-commander-id')
        """)
        
        db.cursor.execute("""
            INSERT INTO inventory (instance_id, scryfall_id, location_id, in_deck)
            VALUES (100, 'card-123', 1, 1)
        """)
        
        db.cursor.execute("INSERT INTO locations (location_id, name) VALUES (1, 'Test Location')")
        
        db.cursor.execute("""
            INSERT INTO copy_links (copy_link_id, inventory_copy_id, edh_deck_id, edh_deck_card_scryfall_id, is_primary, source)
            VALUES (1, 100, 1, 'card-123', 1, 'manual')
        """)
        
        db.commit()
        db.close()
        
        # Unlink
        response = admin_client.post('/deck/1/unlink-copy/1')
        assert response.status_code == 200
        result = json.loads(response.data)
        assert result['success'] is True
        
        # Verify link was deleted and inventory marked as available
        db = CardDB()
        link = db.cursor.execute(
            "SELECT * FROM copy_links WHERE copy_link_id = 1"
        ).fetchone()
        assert link is None
        
        inv = db.cursor.execute(
            "SELECT in_deck FROM inventory WHERE instance_id = 100"
        ).fetchone()
        assert inv['in_deck'] == 0
        db.close()
    
    def test_auto_match_copies(self, clean_db, auth_client, admin_client):
        """Verify auto-matching finds and links best available copies."""
        db = CardDB()
        
        # Setup: Create deck with cards, multiple inventory copies
        db.cursor.execute("""
            INSERT INTO edh_decks (deck_id, deck_name, color_identity, commander_scryfall_id)
            VALUES (1, 'Test Deck', 'RW', 'test-commander-id')
        """)
        
        db.cursor.execute("""
            INSERT INTO card_definitions (deck_id, scryfall_id, card_name)
            VALUES (1, 'card-123', 'Test Card'),
                   (1, 'card-456', 'Second Card')
        """)
        
        # Create inventory copies (NM and LP condition)
        db.cursor.execute("""
            INSERT INTO inventory (instance_id, scryfall_id, location_id, condition, finish, in_deck)
            VALUES (100, 'card-123', 1, 'LP', 'nonfoil', 0),
                   (101, 'card-123', 1, 'NM', 'nonfoil', 0),
                   (200, 'card-456', 1, 'NM', 'nonfoil', 0)
        """)
        
        db.cursor.execute("INSERT INTO locations (location_id, name) VALUES (1, 'Test Location')")
        
        db.commit()
        db.close()
        
        # Run auto-match
        response = admin_client.post('/deck/1/auto-match')
        assert response.status_code == 200
        result = json.loads(response.data)
        assert result['matched'] == 2
        assert result['skipped'] == 0
        
        # Verify NM copies were selected (best copies)
        db = CardDB()
        for card_id, expected_copy_id in [('card-123', 101), ('card-456', 200)]:
            link = db.cursor.execute(
                "SELECT inventory_copy_id FROM copy_links WHERE edh_deck_card_scryfall_id = ?",
                (card_id,)
            ).fetchone()
            assert link is not None
            assert link['inventory_copy_id'] == expected_copy_id
        db.close()


class TestChallengeIntegration:
    """Phase 4: Challenge integration tests."""
    
    def test_challenge_dashboard_view(self, clean_db, auth_client):
        """Verify challenge dashboard displays all decks and their status."""
        db = CardDB()
        
        # Create test decks and challenge slots
        db.cursor.execute("""
            INSERT INTO edh_decks (deck_id, deck_name, edh_color)
            VALUES (1, 'Red Deck', 'RW'),
                   (2, 'Blue Deck', 'UB')
        """)
        
        db.cursor.execute("""
            INSERT INTO challenge_slots (slot_id, color_identity, lifecycle)
            VALUES (1, 'RW', 'active'),
                   (2, 'UB', 'active')
        """)
        
        db.cursor.execute("""
            UPDATE edh_decks SET challenge_slot_id = 1 WHERE deck_id = 1
        """)
        db.cursor.execute("""
            UPDATE edh_decks SET challenge_slot_id = 2 WHERE deck_id = 2
        """)
        
        db.commit()
        db.close()
        
        # Request dashboard
        response = auth_client.get('/challenge/dashboard')
        assert response.status_code == 200
        assert b'Red Deck' in response.data
        assert b'Blue Deck' in response.data
        assert b'RW' in response.data or b'UB' in response.data
    
    def test_challenge_slot_detail_view(self, clean_db, auth_client):
        """Verify challenge slot detail shows deck and game history."""
        db = CardDB()
        
        # Setup: Create slot, deck, and game record
        db.cursor.execute("""
            INSERT INTO edh_decks (deck_id, deck_name, edh_color)
            VALUES (1, 'Test Deck', 'RW')
        """)
        
        db.cursor.execute("""
            INSERT INTO challenge_slots (slot_id, color_identity, lifecycle)
            VALUES (1, 'RW', 'active')
        """)
        
        db.cursor.execute("""
            UPDATE edh_decks SET challenge_slot_id = 1 WHERE deck_id = 1
        """)
        
        db.cursor.execute("""
            INSERT INTO game_records (game_id, edh_deck_id, game_date, result, opponent_count)
            VALUES (1, 1, '2026-11-24', 'W', 3)
        """)
        
        db.commit()
        db.close()
        
        # Request slot detail
        response = auth_client.get('/challenge/1')
        assert response.status_code == 200
        assert b'Test Deck' in response.data
        assert b'RW' in response.data
    
    def test_deck_game_history_view(self, clean_db, auth_client):
        """Verify game history view shows all games and win rate."""
        db = CardDB()
        
        # Setup: Create deck with game history
        db.cursor.execute("""
            INSERT INTO edh_decks (deck_id, deck_name, edh_color)
            VALUES (1, 'Test Deck', 'RW')
        """)
        
        db.cursor.execute("""
            INSERT INTO game_records (game_id, edh_deck_id, game_date, result, opponent_count)
            VALUES (1, 1, '2026-11-24', 'W', 3),
                   (2, 1, '2026-11-23', 'L', 3),
                   (3, 1, '2026-11-22', 'W', 2)
        """)
        
        db.commit()
        db.close()
        
        # Request history
        response = auth_client.get('/deck/1/games')
        assert response.status_code == 200
        assert b'Test Deck' in response.data
        assert b'W' in response.data
        assert b'L' in response.data
    
    def test_challenge_import_json(self, clean_db, admin_client):
        """Verify importing challenge data from JSON."""
        # Prepare test data
        challenge_data = {
            "slots": [
                {"slot_id": 1, "color_identity": "RW", "lifecycle": "active"},
                {"slot_id": 2, "color_identity": "UB", "lifecycle": "active"}
            ],
            "games": [
                {"edh_deck_id": 1, "game_date": "2026-11-24", "result": "W", "opponent_count": 3}
            ]
        }
        
        # Create test file
        import io
        json_file = io.BytesIO(json.dumps(challenge_data).encode())
        
        # Submit import
        response = admin_client.post(
            '/admin/challenge-import',
            data={'file': (json_file, 'test.json')},
            content_type='multipart/form-data'
        )
        
        assert response.status_code == 200
        result = json.loads(response.data)
        assert result['imported'] == 2  # 2 slots
        
        # Verify slots were created
        db = CardDB()
        slots = db.cursor.execute("SELECT COUNT(*) as cnt FROM challenge_slots").fetchone()
        assert slots['cnt'] == 2
        db.close()
    
    def test_challenge_import_duplicate_prevention(self, clean_db, admin_client):
        """Verify duplicate challenge slots are skipped on re-import."""
        db = CardDB()
        
        # Pre-create a slot
        db.cursor.execute("""
            INSERT INTO challenge_slots (slot_id, color_identity, lifecycle)
            VALUES (1, 'RW', 'active')
        """)
        db.commit()
        db.close()
        
        # Try to import the same slot again
        challenge_data = {
            "slots": [
                {"slot_id": 1, "color_identity": "RW", "lifecycle": "active"}
            ],
            "games": []
        }
        
        import io
        json_file = io.BytesIO(json.dumps(challenge_data).encode())
        
        response = admin_client.post(
            '/admin/challenge-import',
            data={'file': (json_file, 'test.json')},
            content_type='multipart/form-data'
        )
        
        assert response.status_code == 200
        result = json.loads(response.data)
        assert result['skipped'] == 1  # Duplicate was skipped
        assert result['imported'] == 0
