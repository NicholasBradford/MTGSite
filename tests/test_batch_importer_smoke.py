"""Tests for batch importer service (Phase 2) - smoke tests."""
import pytest
import hashlib
from services.batch_importer import BatchImporter
from services.card_fetcher import ScryfallCardAccess


@pytest.fixture
def batch_importer(app, clean_db, seed_locations, seed_cards):
    """Create a batch importer with clean database and seeded cards."""
    from db.db_manager import CardDB
    db_instance = CardDB()
    return BatchImporter(db_instance, ScryfallCardAccess())


class TestBatchImporterSmoke:
    """Smoke tests for batch importer service."""
    
    def test_batch_importer_created(self, batch_importer):
        """Test that batch importer can be created."""
        assert batch_importer is not None
        assert hasattr(batch_importer, 'parse_and_preview')
        assert hasattr(batch_importer, 'commit_batch')
        assert hasattr(batch_importer, 'rollback_batch')
    
    def test_check_duplicate_fingerprint_no_prior(self, batch_importer):
        """Test duplicate check on new fingerprint."""
        fingerprint = 'new_fingerprint_xyz123'
        is_duplicate = batch_importer._check_duplicate_fingerprint(fingerprint)
        assert is_duplicate is False
    
    def test_check_duplicate_fingerprint_after_commit(self, batch_importer, clean_db):
        """Test duplicate detection after committing a batch."""
        fp = hashlib.sha256(b'test_duplicate').hexdigest()
        
        # Insert committed batch
        clean_db.execute(
            '''INSERT INTO import_batches (file_fingerprint, format, import_location_id, status)
               VALUES (?, 'manabox', 1, 'committed')''',
            (fp,)
        )
        clean_db.commit()
        
        # Should detect as duplicate
        is_duplicate = batch_importer._check_duplicate_fingerprint(fp)
        assert is_duplicate is True
    
    def test_rollback_batch_status(self, batch_importer, clean_db):
        """Test that rollback sets status correctly."""
        batch_id = clean_db.create_import_batch(
            file_fingerprint=hashlib.sha256(b'test_rollback').hexdigest(),
            format='manabox',
            import_location_id=1
        )
        
        result = batch_importer.rollback_batch(batch_id)
        assert result['success'] is True
        
        # Verify status
        batch = clean_db.cursor.execute(
            'SELECT status FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        assert batch['status'] == 'rolled_back'


class TestBatchImporterCSVParsing:
    """Test CSV parsing with real batch importer."""
    
    def test_parse_manabox_csv_basic(self, batch_importer):
        """Test basic ManaBox CSV parsing doesn't crash."""
        csv_content = b"""Count,Name,Edition,Card Number,Foil,Finish,Condition
1,Black Lotus,Limited Edition (Alpha),1,No,NM,NM
"""
        
        # Should return rows and/or errors, but not crash
        rows, errors = batch_importer._parse_manabox_csv(csv_content, 1)
        assert isinstance(rows, list)
        assert isinstance(errors, list)
    
    def test_parse_deckbox_csv_basic(self, batch_importer):
        """Test basic Deckbox CSV parsing doesn't crash."""
        csv_content = b"""Count,Tradelist Count,Name,Edition,Card Number,Condition,Language,Foil,Signed,Artist Notes,Collector Notes
1,0,Black Lotus,Limited Edition (Alpha),1,NM,English,No,No,,
"""
        
        # Should return rows and/or errors, but not crash
        rows, errors = batch_importer._parse_deckbox_csv(csv_content, 1)
        assert isinstance(rows, list)
        assert isinstance(errors, list)
    
    def test_parse_manabox_missing_columns_reports_error(self, batch_importer):
        """Test that missing columns are reported as errors."""
        csv_content = b"""Count,Name,Card Number
1,Black Lotus,1
"""
        
        rows, errors = batch_importer._parse_manabox_csv(csv_content, 1)
        # Should have errors because Edition is missing
        assert len(errors) > 0 or len(rows) == 0
    
    def test_parse_deckbox_missing_columns_reports_error(self, batch_importer):
        """Test that missing columns are reported as errors."""
        csv_content = b"""Count,Tradelist Count,Name,Card Number
1,0,Black Lotus,1
"""
        
        rows, errors = batch_importer._parse_deckbox_csv(csv_content, 1)
        # Should have errors
        assert len(errors) > 0 or len(rows) == 0


class TestBatchCommitmentSmoke:
    """Smoke tests for batch commitment."""
    
    def test_commit_batch_with_valid_row(self, batch_importer, clean_db):
        """Test committing batch with at least one valid row."""
        batch_id = clean_db.create_import_batch(
            file_fingerprint=hashlib.sha256(b'test_commit').hexdigest(),
            format='manabox',
            import_location_id=1
        )
        
        # Add a row with Black Lotus
        clean_db.add_import_row(batch_id, {
            'quantity': 1,
            'scryfall_id': '56b97199-5fad-4a93-8f9c-5a4e9e5eb1f1',
            'finish': 'nonfoil',
            'condition': 'NM'
        })
        
        # Should commit
        result = batch_importer.commit_batch(batch_id)
        assert result['success'] is True
        assert result['copies_created'] >= 1
        
        # Verify status changed
        batch = clean_db.cursor.execute(
            'SELECT status FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        assert batch['status'] == 'committed'
    
    def test_commit_empty_batch_raises_error(self, batch_importer, clean_db):
        """Test that committing empty batch raises ValueError."""
        batch_id = clean_db.create_import_batch(
            file_fingerprint=hashlib.sha256(b'test_empty').hexdigest(),
            format='manabox',
            import_location_id=1
        )
        
        # Try to commit without rows
        with pytest.raises(ValueError):
            batch_importer.commit_batch(batch_id)
