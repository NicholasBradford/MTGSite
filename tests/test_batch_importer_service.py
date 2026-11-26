"""Tests for batch importer service (Phase 2)."""
import pytest
from io import BytesIO
from services.batch_importer import BatchImporter
from db.db_manager import CardDB
from services.card_fetcher import ScryfallCardAccess


@pytest.fixture
def batch_importer(app, clean_db, seed_locations):
    """Create a batch importer with clean database."""
    # The CardDB is a singleton from the app module, so we just create a BatchImporter
    from db.db_manager import CardDB
    # Create a new CardDB instance pointing to the same database
    db_instance = CardDB()
    return BatchImporter(db_instance, ScryfallCardAccess())


class TestManaBoxCSVParsing:
    """Test ManaBox CSV format parsing."""
    
    def test_parse_manabox_valid_csv(self, batch_importer, seed_expansion_sets, seed_card_definitions):
        """Test parsing valid ManaBox CSV."""
        csv_content = b"""Count,Name,Edition,Card Number,Foil,Finish,Condition
1,Black Lotus,Limited Edition (Alpha),1,No,NM,NM
1,Black Lotus,Limited Edition (Alpha),1,Yes,Foil,NM
2,Lightning Bolt,Limited Edition (Alpha),2,No,NM,LP
"""
        
        rows, errors = batch_importer._parse_manabox_csv(csv_content, 'default')
        
        assert len(errors) == 0
        assert len(rows) == 3
        # First row should be unfoiled Black Lotus
        assert rows[0]['quantity'] == 1
        assert rows[0]['scryfall_id'] is not None
        assert rows[0]['finish'] == 'nonfoil'
        assert rows[0]['condition'] == 'NM'
        
        # Second row should be foiled Black Lotus
        assert rows[1]['quantity'] == 1
        assert rows[1]['finish'] == 'foil'
    
    def test_parse_manabox_missing_required_columns(self, batch_importer):
        """Test parsing ManaBox CSV with missing required columns."""
        csv_content = b"""Count,Name,Card Number
1,Black Lotus,1
"""
        
        rows, errors = batch_importer._parse_manabox_csv(csv_content, 'default')
        
        assert len(errors) > 0
        assert any('Edition' in str(e) for e in errors)
    
    def test_parse_manabox_unresolved_card(self, batch_importer):
        """Test parsing ManaBox CSV with card that can't be resolved."""
        csv_content = b"""Count,Name,Edition,Card Number,Foil,Finish,Condition
1,Nonexistent Card,Limited Edition (Alpha),999,No,NM,NM
"""
        
        rows, errors = batch_importer._parse_manabox_csv(csv_content, 'default')
        
        # Unresolved cards should produce an error
        assert len(errors) > 0 or len(rows) == 0
    
    def test_parse_manabox_invalid_quantity(self, batch_importer, seed_expansion_sets, seed_card_definitions):
        """Test parsing ManaBox CSV with invalid quantity."""
        csv_content = b"""Count,Name,Edition,Card Number,Foil,Finish,Condition
abc,Black Lotus,Limited Edition (Alpha),1,No,NM,NM
"""
        
        rows, errors = batch_importer._parse_manabox_csv(csv_content, 'default')
        
        assert len(errors) > 0
    
    def test_parse_manabox_condition_normalization(self, batch_importer, seed_expansion_sets, seed_card_definitions):
        """Test that ManaBox conditions are normalized correctly."""
        csv_content = b"""Count,Name,Edition,Card Number,Foil,Finish,Condition
1,Black Lotus,Limited Edition (Alpha),1,No,NM,NM
1,Black Lotus,Limited Edition (Alpha),1,No,NM,LP
1,Black Lotus,Limited Edition (Alpha),1,No,NM,MP
1,Black Lotus,Limited Edition (Alpha),1,No,NM,HP
1,Black Lotus,Limited Edition (Alpha),1,No,NM,PO
"""
        
        rows, errors = batch_importer._parse_manabox_csv(csv_content, 'default')
        
        assert len(errors) == 0
        assert len(rows) == 5
        
        conditions = [row['condition'] for row in rows]
        assert 'NM' in conditions
        assert 'LP' in conditions
        assert 'MP' in conditions
        assert 'HP' in conditions
        assert 'PO' in conditions


class TestDeckboxCSVParsing:
    """Test Deckbox CSV format parsing."""
    
    def test_parse_deckbox_valid_csv(self, batch_importer, seed_expansion_sets, seed_card_definitions):
        """Test parsing valid Deckbox CSV."""
        csv_content = b"""Count,Tradelist Count,Name,Edition,Card Number,Condition,Language,Foil,Signed,Artist Notes,Collector Notes
1,0,Black Lotus,Limited Edition (Alpha),1,NM,English,No,No,,
2,0,Lightning Bolt,Limited Edition (Alpha),2,LP,English,No,No,,
1,0,Black Lotus,Limited Edition (Alpha),1,NM,English,Yes,No,,
"""
        
        rows, errors = batch_importer._parse_deckbox_csv(csv_content, 'default')
        
        assert len(errors) == 0
        assert len(rows) == 3
        assert rows[0]['quantity'] == 1
        assert rows[1]['quantity'] == 2
        assert rows[2]['finish'] == 'foil'
    
    def test_parse_deckbox_missing_required_columns(self, batch_importer):
        """Test parsing Deckbox CSV with missing required columns."""
        csv_content = b"""Count,Tradelist Count,Name,Card Number
1,0,Black Lotus,1
"""
        
        rows, errors = batch_importer._parse_deckbox_csv(csv_content, 'default')
        
        assert len(errors) > 0
    
    def test_parse_deckbox_unresolved_card(self, batch_importer):
        """Test parsing Deckbox CSV with card that can't be resolved."""
        csv_content = b"""Count,Tradelist Count,Name,Edition,Card Number,Condition,Language,Foil,Signed,Artist Notes,Collector Notes
1,0,Nonexistent Card,Limited Edition (Alpha),999,NM,English,No,No,,
"""
        
        rows, errors = batch_importer._parse_deckbox_csv(csv_content, 'default')
        
        assert len(errors) > 0 or len(rows) == 0
    
    def test_parse_deckbox_condition_normalization(self, batch_importer, seed_expansion_sets, seed_card_definitions):
        """Test that Deckbox conditions are normalized correctly."""
        csv_content = b"""Count,Tradelist Count,Name,Edition,Card Number,Condition,Language,Foil,Signed,Artist Notes,Collector Notes
1,0,Black Lotus,Limited Edition (Alpha),1,NM,English,No,No,,
1,0,Black Lotus,Limited Edition (Alpha),1,LP,English,No,No,,
1,0,Black Lotus,Limited Edition (Alpha),1,MP,English,No,No,,
1,0,Black Lotus,Limited Edition (Alpha),1,HP,English,No,No,,
1,0,Black Lotus,Limited Edition (Alpha),1,PO,English,No,No,,
"""
        
        rows, errors = batch_importer._parse_deckbox_csv(csv_content, 'default')
        
        assert len(errors) == 0
        assert len(rows) == 5


class TestFingerprintValidation:
    """Test fingerprint-based duplicate detection."""
    
    def test_check_duplicate_fingerprint_no_prior_import(self, batch_importer):
        """Test that new fingerprint doesn't match any prior imports."""
        fingerprint = 'abc123def456'
        is_duplicate = batch_importer._check_duplicate_fingerprint(fingerprint)
        
        assert is_duplicate is False
    
    def test_check_duplicate_fingerprint_matches_committed_batch(self, batch_importer, clean_db):
        """Test that fingerprint matches a previously committed batch."""
        fingerprint = 'test_fingerprint_123'
        
        # Create a committed batch with this fingerprint
        clean_db.cursor.execute(
            '''INSERT INTO import_batches (file_fingerprint, format, import_location_id, status)
               VALUES (?, 'manabox', 1, 'committed')''',
            (fingerprint,)
        )
        clean_db.commit()
        
        # Check should find it
        is_duplicate = batch_importer._check_duplicate_fingerprint(fingerprint)
        assert is_duplicate is True
    
    def test_check_duplicate_fingerprint_ignores_rolled_back(self, batch_importer, clean_db):
        """Test that fingerprint doesn't match rolled-back batches."""
        fingerprint = 'rollback_fingerprint_123'
        
        # Create a rolled-back batch
        clean_db.cursor.execute(
            '''INSERT INTO import_batches (file_fingerprint, format, import_location_id, status)
               VALUES (?, 'manabox', 1, 'rolled_back')''',
            (fingerprint,)
        )
        clean_db.commit()
        
        # Check should not find it
        is_duplicate = batch_importer._check_duplicate_fingerprint(fingerprint)
        assert is_duplicate is False


class TestBatchCommitment:
    """Test batch commitment to inventory."""
    
    def test_commit_batch_creates_inventory_copies(self, batch_importer, seed_expansion_sets, seed_card_definitions, clean_db):
        """Test that committing a batch creates inventory copies."""
        # Create a batch with some rows
        batch_id = clean_db.create_import_batch(
            file_fingerprint='test_fp_123',
            format='manabox',
            import_location_id=1
        )
        
        # Add rows
        rows = [
            {
                'quantity': 1,
                'scryfall_id': '56b97199-5fad-4a93-8f9c-5a4e9e5eb1f1',  # Black Lotus
                'finish': 'nonfoil',
                'condition': 'NM'
            },
            {
                'quantity': 2,
                'scryfall_id': 'fb010c6d-6bef-491c-a359-6b4759d517e6',  # Lightning Bolt
                'finish': 'nonfoil',
                'condition': 'LP'
            }
        ]
        
        for row in rows:
            clean_db.add_import_row(batch_id, row)
        
        # Commit the batch
        result = batch_importer.commit_batch(batch_id)
        
        assert result['success'] is True
        assert result['copies_created'] == 3  # 1 Black Lotus + 2 Lightning Bolt
        
        # Verify inventory has the copies
        inventory_count = clean_db.cursor.execute('SELECT COUNT(*) as count FROM inventory WHERE in_deck = 0').fetchone()
        assert inventory_count['count'] >= 3
    
    def test_commit_batch_updates_status(self, batch_importer, seed_expansion_sets, seed_card_definitions, clean_db):
        """Test that batch status is set to 'committed' after commit."""
        batch_id = clean_db.create_import_batch(
            file_fingerprint='test_fp_456',
            format='manabox',
            import_location_id=1
        )
        
        batch_importer.commit_batch(batch_id)
        
        # Check status
        batch = clean_db.cursor.execute(
            'SELECT status FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        assert batch['status'] == 'committed'
    
    def test_commit_empty_batch_fails(self, batch_importer, clean_db):
        """Test that committing an empty batch fails."""
        batch_id = clean_db.create_import_batch(
            file_fingerprint='test_fp_empty',
            format='manabox',
            import_location_id=1
        )
        
        # Try to commit without adding rows
        with pytest.raises(ValueError, match='No rows'):
            batch_importer.commit_batch(batch_id)


class TestBatchRollback:
    """Test batch rollback."""
    
    def test_rollback_batch_deletes_rows(self, batch_importer, seed_expansion_sets, seed_card_definitions, clean_db):
        """Test that rollback deletes all rows in batch."""
        batch_id = clean_db.create_import_batch(
            file_fingerprint='test_fp_rollback',
            format='manabox',
            import_location_id=1
        )
        
        # Add a row
        clean_db.add_import_row(batch_id, {
            'quantity': 1,
            'scryfall_id': '56b97199-5fad-4a93-8f9c-5a4e9e5eb1f1',  # Black Lotus
            'finish': 'nonfoil',
            'condition': 'NM'
        })
        
        # Rollback
        result = batch_importer.rollback_batch(batch_id)
        
        assert result['success'] is True
        
        # Check rows are deleted
        rows = clean_db.cursor.execute(
            'SELECT COUNT(*) as count FROM import_rows WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        assert rows['count'] == 0
    
    def test_rollback_batch_updates_status(self, batch_importer, clean_db):
        """Test that batch status is set to 'rolled_back' after rollback."""
        batch_id = clean_db.create_import_batch(
            file_fingerprint='test_fp_rb2',
            format='manabox',
            import_location_id=1
        )
        
        batch_importer.rollback_batch(batch_id)
        
        # Check status
        batch = clean_db.cursor.execute(
            'SELECT status FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        assert batch['status'] == 'rolled_back'


class TestParseAndPreview:
    """Test parse_and_preview endpoint."""
    
    def test_parse_and_preview_manabox(self, batch_importer, seed_expansion_sets, seed_card_definitions):
        """Test parse_and_preview with ManaBox format."""
        csv_content = b"""Count,Name,Edition,Card Number,Foil,Finish,Condition
1,Black Lotus,Limited Edition (Alpha),1,No,NM,NM
2,Lightning Bolt,Limited Edition (Alpha),2,No,NM,LP
"""
        
        result = batch_importer.parse_and_preview(csv_content, 'manabox', 1)
        
        assert result['success'] is True
        assert result['batch_id'] is not None
        assert result['rows_parsed'] == 2
        assert result['errors'] == []
        assert 'rows' in result
        assert len(result['rows']) == 2
    
    def test_parse_and_preview_deckbox(self, batch_importer, seed_expansion_sets, seed_card_definitions):
        """Test parse_and_preview with Deckbox format."""
        csv_content = b"""Count,Tradelist Count,Name,Edition,Card Number,Condition,Language,Foil,Signed,Artist Notes,Collector Notes
1,0,Black Lotus,Limited Edition (Alpha),1,NM,English,No,No,,
1,0,Lightning Bolt,Limited Edition (Alpha),2,LP,English,No,No,,
"""
        
        result = batch_importer.parse_and_preview(csv_content, 'deckbox', 1)
        
        assert result['success'] is True
        assert result['rows_parsed'] == 2
        assert len(result['rows']) == 2
    
    def test_parse_and_preview_detects_duplicate_fingerprint(self, batch_importer, seed_expansion_sets, seed_card_definitions, clean_db):
        """Test that parse_and_preview detects duplicate fingerprints."""
        csv_content = b"""Count,Name,Edition,Card Number,Foil,Finish,Condition
1,Black Lotus,Limited Edition (Alpha),1,No,NM,NM
"""
        
        # First parse should succeed
        result1 = batch_importer.parse_and_preview(csv_content, 'manabox', 1)
        assert result1['success'] is True
        
        # Commit it
        batch_importer.commit_batch(result1['batch_id'])
        
        # Second parse with same content should detect duplicate
        result2 = batch_importer.parse_and_preview(csv_content, 'manabox', 1)
        
        # Should warn about duplicate (or fail depending on implementation)
        assert 'duplicate' in str(result2).lower() or result2.get('warning') is not None
    
    def test_parse_and_preview_handles_parse_errors(self, batch_importer):
        """Test that parse_and_preview returns errors from parsing."""
        csv_content = b"""Count,Name,Card Number
1,Black Lotus,1
"""  # Missing required columns
        
        result = batch_importer.parse_and_preview(csv_content, 'manabox', 1)
        
        # Should have errors but not crash
        assert 'errors' in result or result['success'] is False
