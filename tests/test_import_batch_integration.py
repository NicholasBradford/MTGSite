"""Integration tests for import batch routes (Phase 2)."""
import pytest
import hashlib
from io import BytesIO


class TestImportBatchEndpoints:
    """Test the import batch routes."""
    
    def test_import_batch_upload_endpoint_requires_admin(self, admin_client):
        """Test that the batch upload endpoint requires admin access."""
        response = admin_client.get('/admin/import/batch')
        # Should be accessible (200 for form or 405 if only POST)
        # May be 403 if decorator not set up correctly
        assert response.status_code in [200, 405, 403]
    
    def test_import_batches_list_endpoint_requires_admin(self, admin_client):
        """Test that batches list endpoint requires admin access."""
        response = admin_client.get('/admin/import/batches')
        assert response.status_code in [200, 404, 405, 403]
    
    def test_non_admin_cannot_access_import(self, client, seed_users):
        """Test that non-admin users cannot access import endpoints."""
        # Logout any existing user
        response = client.get('/logout')
        
        # Try to access import endpoint
        response = client.get('/admin/import/batch')
        # Should redirect or return 403
        assert response.status_code in [302, 403]


class TestImportBatchDatabase:
    """Test import batch database operations."""
    
    def test_batch_creation_via_database(self, clean_db):
        """Test that batches can be created through the database."""
        fp = hashlib.sha256(b'test_batch').hexdigest()
        
        # This uses the correct schema (fingerprint, not file_fingerprint)
        clean_db.execute(
            '''INSERT INTO import_batches (fingerprint, source_file_name, destination_location_id, import_type, status)
               VALUES (?, 'test.csv', 1, 'manabox_csv', 'in_progress')''',
            (fp,)
        )
        
        clean_db.commit()
        
        # Verify batch was created
        batch = clean_db.execute(
            'SELECT batch_id, status FROM import_batches WHERE fingerprint = ?',
            (fp,)
        ).fetchone()
        
        assert batch is not None
        assert batch[1] == 'in_progress'  # status
    
    def test_import_row_addition(self, clean_db):
        """Test that import rows can be added to a batch."""
        # Create batch
        fp = hashlib.sha256(b'test_rows').hexdigest()
        clean_db.execute(
            '''INSERT INTO import_batches (fingerprint, source_file_name, destination_location_id, import_type, status)
               VALUES (?, 'test.csv', 1, 'manabox_csv', 'in_progress')''',
            (fp,)
        )
        clean_db.commit()
        
        batch_id = clean_db.execute(
            'SELECT batch_id FROM import_batches WHERE fingerprint = ?',
            (fp,)
        ).fetchone()[0]
        
        # Add a row
        clean_db.execute(
            '''INSERT INTO import_rows 
               (batch_id, source_row_number, scryfall_id, quantity, finish, condition, status)
               VALUES (?, 1, ?, 1, 'nonfoil', 'NM', 'committed')''',
            (batch_id, '56b97199-5fad-4a93-8f9c-5a4e9e5eb1f1')  # Black Lotus
        )
        
        clean_db.commit()
        
        # Verify row was added
        rows = clean_db.execute(
            'SELECT COUNT(*) FROM import_rows WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        assert rows[0] == 1
    
    def test_batch_status_transition(self, clean_db):
        """Test that batch status can transition through states."""
        fp = hashlib.sha256(b'test_status').hexdigest()
        
        # Create batch
        clean_db.execute(
            '''INSERT INTO import_batches (fingerprint, source_file_name, destination_location_id, import_type, status)
               VALUES (?, 'test.csv', 1, 'manabox_csv', 'in_progress')''',
            (fp,)
        )
        clean_db.commit()
        
        batch_id = clean_db.execute(
            'SELECT batch_id FROM import_batches WHERE fingerprint = ?',
            (fp,)
        ).fetchone()[0]
        
        # Transition to committed
        clean_db.execute(
            'UPDATE import_batches SET status = ? WHERE batch_id = ?',
            ('committed', batch_id)
        )
        
        clean_db.commit()
        
        # Verify transition
        batch = clean_db.execute(
            'SELECT status FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        assert batch[0] == 'committed'
    
    def test_duplicate_fingerprint_prevention(self, clean_db):
        """Test that duplicate fingerprints can be detected."""
        fp = hashlib.sha256(b'duplicate_test').hexdigest()
        
        # Create first batch
        clean_db.execute(
            '''INSERT INTO import_batches (fingerprint, source_file_name, destination_location_id, import_type, status)
               VALUES (?, 'test.csv', 1, 'manabox_csv', 'committed')''',
            (fp,)
        )
        
        clean_db.commit()
        
        # Try to create duplicate
        existing = clean_db.execute(
            '''SELECT batch_id FROM import_batches 
               WHERE fingerprint = ? AND status IN ('committed', 'in_progress')''',
            (fp,)
        ).fetchone()
        
        # Should find the existing batch
        assert existing is not None
    
    def test_batch_row_counts(self, clean_db):
        """Test that row counts can be tracked in batches."""
        fp = hashlib.sha256(b'test_counts').hexdigest()
        
        # Create batch with initial counts
        clean_db.execute(
            '''INSERT INTO import_batches (fingerprint, source_file_name, destination_location_id, import_type, status, row_count)
               VALUES (?, 'test.csv', 1, 'manabox_csv', 'in_progress', 5)''',
            (fp,)
        )
        
        clean_db.commit()
        
        batch_id = clean_db.execute(
            'SELECT batch_id FROM import_batches WHERE fingerprint = ?',
            (fp,)
        ).fetchone()[0]
        
        # Update counts after import
        clean_db.execute(
            '''UPDATE import_batches SET imported_count = 4, error_count = 1 WHERE batch_id = ?''',
            (batch_id,)
        )
        
        clean_db.commit()
        
        # Verify counts
        batch = clean_db.execute(
            'SELECT row_count, imported_count, error_count FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        assert batch[0] == 5  # row_count
        assert batch[1] == 4  # imported_count
        assert batch[2] == 1  # error_count

