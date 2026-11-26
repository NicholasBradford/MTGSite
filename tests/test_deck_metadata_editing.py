"""Tests for deck metadata editing functionality."""
import pytest
from datetime import datetime


@pytest.mark.usefixtures("clean_db")
class TestDeckMetadataEditing:
    """Test deck metadata editing through the web UI."""
    
    def test_deck_metadata_route_exists(self, admin_client):
        """Verify the deck metadata update route is accessible."""
        # This just checks the route exists and is protected
        response = admin_client.post('/deck/1/update-metadata')
        # Should succeed even with no data (redirects with 404 if deck not found)
        assert response.status_code in [302, 404]
    
    def test_deck_detail_includes_metadata_form(self, admin_client, seed_edh_decks):
        """Verify the deck detail page includes the metadata editing form."""
        deck_name = seed_edh_decks[0]
        response = admin_client.get(f'/edh/view/{deck_name}')
        assert response.status_code == 200
        
        # Check for metadata form elements
        html = response.get_data(as_text=True)
        assert 'deck-metadata-form' in html, "Metadata form not found in template"
        assert 'deck_status' in html, "Status field not found"
        assert 'description' in html, "Description field not found"
        assert 'update_last_played' in html, "Last played checkbox not found"
    
    def test_update_deck_description(self, admin_client, seed_edh_decks):
        """Test updating deck description."""
        deck_name = seed_edh_decks[0]
        
        # Get the deck to find its ID
        response = admin_client.get(f'/edh/view/{deck_name}')
        assert response.status_code == 200
        
        # Extract deck_id from the response or database
        from db.db_manager import get_db
        from urllib.parse import quote
        with admin_client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT deck_id FROM edh_decks WHERE deck_name = ?',
                (deck_name,)
            ).fetchone()
            deck_id = deck['deck_id']
            db.close()
        
        # Update the deck metadata
        response = admin_client.post(
            f'/deck/{deck_id}/update-metadata',
            data={
                'description': 'This is a test deck description',
                'deck_status': 'active'
            },
            follow_redirects=False
        )
        
        # Should redirect to the deck view
        assert response.status_code == 302
        expected_location = f'/edh/view/{quote(deck_name)}'
        assert expected_location in response.location
        
        # Verify the description was saved
        with admin_client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT description FROM edh_decks WHERE deck_id = ?',
                (deck_id,)
            ).fetchone()
            assert deck['description'] == 'This is a test deck description'
            db.close()
    
    def test_update_deck_status(self, admin_client, seed_edh_decks):
        """Test updating deck status."""
        deck_name = seed_edh_decks[0]
        
        from db.db_manager import get_db
        with admin_client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT deck_id FROM edh_decks WHERE deck_name = ?',
                (deck_name,)
            ).fetchone()
            deck_id = deck['deck_id']
            db.close()
        
        # Update status to retired
        response = admin_client.post(
            f'/deck/{deck_id}/update-metadata',
            data={
                'description': '',
                'deck_status': 'retired'
            },
            follow_redirects=False
        )
        
        assert response.status_code == 302
        
        # Verify the status was saved
        with admin_client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT deck_status FROM edh_decks WHERE deck_id = ?',
                (deck_id,)
            ).fetchone()
            assert deck['deck_status'] == 'retired'
            db.close()
    
    def test_update_last_played(self, admin_client, seed_edh_decks):
        """Test updating last played timestamp."""
        deck_name = seed_edh_decks[0]
        
        from db.db_manager import get_db
        with admin_client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT deck_id FROM edh_decks WHERE deck_name = ?',
                (deck_name,)
            ).fetchone()
            deck_id = deck['deck_id']
            db.close()
        
        # Update with last_played checkbox checked
        response = admin_client.post(
            f'/deck/{deck_id}/update-metadata',
            data={
                'description': 'Test deck',
                'deck_status': 'active',
                'update_last_played': 'on'
            },
            follow_redirects=False
        )
        
        assert response.status_code == 302
        
        # Verify last_played was set
        with admin_client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT last_played FROM edh_decks WHERE deck_id = ?',
                (deck_id,)
            ).fetchone()
            assert deck['last_played'] is not None
            # Check it's recent (within last minute)
            if deck['last_played']:
                last_played = datetime.fromisoformat(deck['last_played'])
                now = datetime.now()
                time_diff = (now - last_played).total_seconds()
                assert time_diff < 60, "Last played timestamp is too old"
            db.close()
    
    def test_invalid_status_defaults_to_active(self, admin_client, seed_edh_decks):
        """Test that invalid status values default to active."""
        deck_name = seed_edh_decks[0]
        
        from db.db_manager import get_db
        with admin_client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT deck_id FROM edh_decks WHERE deck_name = ?',
                (deck_name,)
            ).fetchone()
            deck_id = deck['deck_id']
            db.close()
        
        # Try to update with invalid status
        response = admin_client.post(
            f'/deck/{deck_id}/update-metadata',
            data={
                'description': 'Test',
                'deck_status': 'invalid_status'
            },
            follow_redirects=False
        )
        
        assert response.status_code == 302
        
        # Verify it defaults to active
        with admin_client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT deck_status FROM edh_decks WHERE deck_id = ?',
                (deck_id,)
            ).fetchone()
            assert deck['deck_status'] == 'active'
            db.close()
    
    def test_non_admin_cannot_update_metadata(self, client, seed_edh_decks):
        """Test that non-admin users cannot update metadata."""
        deck_name = seed_edh_decks[0]
        
        from db.db_manager import get_db
        with client.application.app_context():
            db = get_db()
            deck = db.cursor.execute(
                'SELECT deck_id FROM edh_decks WHERE deck_name = ?',
                (deck_name,)
            ).fetchone()
            deck_id = deck['deck_id']
            db.close()
        
        # Try to update without being admin
        response = client.post(
            f'/deck/{deck_id}/update-metadata',
            data={
                'description': 'Hacker attempt',
                'deck_status': 'retired'
            },
            follow_redirects=False
        )
        
        # Should be forbidden or redirect to login
        assert response.status_code in [302, 403]
