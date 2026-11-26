"""Batch import service for handling CSV imports with duplicate detection and resolution."""
import csv
import io
import hashlib
from decimal import Decimal
from typing import List, Dict, Tuple, Optional

from db.db_manager import CardDB


class BatchParseError(Exception):
    """Raised when batch parsing or validation fails."""
    pass


class BatchImporter:
    """Handles CSV import batches with duplicate detection and resolution."""
    
    def __init__(self, db: CardDB, scryfall_access):
        self.db = db
        self.scryfall_access = scryfall_access
    
    def parse_and_preview(
        self,
        content: bytes,
        file_name: str,
        import_type: str,
        destination_location_id: int
    ) -> Tuple[int, str, List[Dict]]:
        """
        Parse CSV file, create batch, and return preview.
        
        Args:
            content: File content as bytes
            file_name: Original file name
            import_type: 'manabox_csv', 'deckbox_csv', etc.
            destination_location_id: Default location for imports
        
        Returns:
            Tuple of (batch_id, fingerprint, preview_rows)
        
        Raises:
            BatchParseError: If parsing or batch creation fails
        """
        # Calculate fingerprint
        fingerprint = hashlib.sha256(content).hexdigest()
        
        # Check for existing batch with same fingerprint
        existing = self.db.cursor.execute(
            "SELECT batch_id FROM import_batches WHERE fingerprint = ? AND status IN ('committed', 'in_progress')",
            (fingerprint,)
        ).fetchone()
        
        if existing:
            raise BatchParseError(f'File already imported (batch {existing["batch_id"]})')
        
        # Parse CSV based on type
        if import_type == 'manabox_csv':
            rows = self._parse_manabox_csv(content)
        elif import_type == 'deckbox_csv':
            rows = self._parse_deckbox_csv(content)
        else:
            raise BatchParseError(f'Unknown import type: {import_type}')
        
        if not rows:
            raise BatchParseError('No valid rows found in file')
        
        # Create batch
        batch_id, fp = self.db.create_import_batch(
            content=content,
            file_name=file_name,
            destination_location_id=destination_location_id,
            import_type=import_type
        )
        
        # Add rows to batch
        preview = []
        for i, row in enumerate(rows, start=1):
            self.db.add_import_row(
                batch_id=batch_id,
                row_number=i,
                scryfall_id=row.get('scryfall_id'),
                quantity=row.get('quantity', 1),
                finish=row.get('finish', 'nonfoil'),
                condition=row.get('condition', 'NM'),
                language=row.get('language', 'en')
            )
            
            preview.append({
                'row_number': i,
                'card_name': row.get('card_name'),
                'scryfall_id': row.get('scryfall_id'),
                'quantity': row.get('quantity', 1),
                'finish': row.get('finish', 'nonfoil'),
                'condition': row.get('condition', 'NM'),
                'status': 'committed'
            })
        
        self.db.commit()
        
        return batch_id, fingerprint, preview
    
    def _parse_manabox_csv(self, content: bytes) -> List[Dict]:
        """
        Parse ManaBox CSV format.
        
        Expected columns: Quantity, Card Name, Set Code, Collector Number, Finish, Condition, Language
        """
        text = content.decode('utf-8')
        reader = csv.DictReader(io.StringIO(text))
        
        rows = []
        for row_num, row in enumerate(reader, start=2):  # Skip header
            try:
                # Map ManaBox columns
                quantity = int(row.get('Quantity', 1))
                card_name = row.get('Card Name', '').strip()
                set_code = row.get('Set Code', '').strip().lower()
                collector_number = row.get('Collector Number', '').strip()
                finish = row.get('Finish', 'nonfoil').strip().lower()
                condition = row.get('Condition', 'NM').strip().upper()
                language = row.get('Language', 'en').strip()
                
                if not card_name or not set_code or not collector_number:
                    continue
                
                # Resolve card to Scryfall ID
                scryfall_id = self._resolve_card(set_code, collector_number)
                if not scryfall_id:
                    continue
                
                rows.append({
                    'card_name': card_name,
                    'scryfall_id': scryfall_id,
                    'quantity': quantity,
                    'finish': finish,
                    'condition': condition,
                    'language': language
                })
            
            except (ValueError, KeyError) as e:
                continue
        
        return rows
    
    def _parse_deckbox_csv(self, content: bytes) -> List[Dict]:
        """
        Parse Deckbox CSV format.
        
        Expected columns: Count, Tradelist Count, Name, Edition, Card Number, Condition, Language, Foil, Signed, Altered, Misprint, Proxied, Graded, Graded Value
        """
        text = content.decode('utf-8')
        reader = csv.DictReader(io.StringIO(text))
        
        rows = []
        for row_num, row in enumerate(reader, start=2):  # Skip header
            try:
                # Map Deckbox columns
                quantity = int(row.get('Count', row.get('Tradelist Count', 1)))
                card_name = row.get('Name', '').strip()
                edition = row.get('Edition', '').strip().lower()
                card_number = row.get('Card Number', '').strip()
                condition = row.get('Condition', 'NM').strip().upper()
                language = row.get('Language', 'en').strip()
                foil = row.get('Foil', 'No').strip().lower()
                
                if not card_name or not edition or not card_number:
                    continue
                
                # Resolve card to Scryfall ID
                scryfall_id = self._resolve_card(edition, card_number)
                if not scryfall_id:
                    continue
                
                finish = 'foil' if foil == 'yes' else 'nonfoil'
                
                rows.append({
                    'card_name': card_name,
                    'scryfall_id': scryfall_id,
                    'quantity': quantity,
                    'finish': finish,
                    'condition': condition,
                    'language': language
                })
            
            except (ValueError, KeyError) as e:
                continue
        
        return rows
    
    def _resolve_card(self, set_code: str, collector_number: str) -> Optional[str]:
        """
        Resolve set code + collector number to Scryfall ID.
        
        Uses Scryfall API to look up card.
        """
        try:
            card = self.scryfall_access.get_card_by_set_collector(set_code, collector_number)
            if card and 'id' in card:
                return card['id']
        except Exception:
            pass
        
        return None
    
    def get_resolution_options(
        self,
        scryfall_id: str,
        finish: str,
        condition: str,
        quantity: int
    ) -> List[Dict]:
        """
        Get resolution options for ambiguous row.
        
        Returns list of potential Scryfall IDs if card could not be uniquely resolved.
        """
        # For now, return empty list (card resolution is handled during parse)
        # In future, this could show alternative printings/languages
        return []
    
    def commit_batch(self, batch_id: int) -> Dict:
        """
        Commit batch to inventory.
        
        Creates actual inventory rows from import_rows.
        
        Returns:
            Dict with counts of imported/failed
        """
        # Get all committed rows in batch
        rows = self.db.cursor.execute(
            '''SELECT row_id, scryfall_id, quantity, finish, condition, language
               FROM import_rows WHERE batch_id = ? AND status = 'committed'
               ORDER BY source_row_number''',
            (batch_id,)
        ).fetchall()
        
        created_copy_ids = []
        failed_count = 0
        
        # Get destination location
        batch = self.db.cursor.execute(
            'SELECT destination_location_id FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        destination_location_id = batch['destination_location_id']
        
        # Create inventory copies for each row
        for row in rows:
            try:
                for _ in range(row['quantity']):
                    self.db.cursor.execute(
                        '''INSERT INTO inventory (scryfall_id, finish, condition, location_id, is_tradeable, in_deck, added, batch_id)
                           VALUES (?, ?, ?, ?, 0, 0, CURRENT_TIMESTAMP, ?)''',
                        (row['scryfall_id'], row['finish'], row['condition'], destination_location_id, batch_id)
                    )
                    created_copy_ids.append(self.db.cursor.lastrowid)
            
            except Exception as e:
                failed_count += 1
        
        # Update batch status
        self.db.cursor.execute(
            '''UPDATE import_batches SET status = 'committed', imported_count = ?, completed_at = CURRENT_TIMESTAMP
               WHERE batch_id = ?''',
            (len(created_copy_ids), batch_id)
        )
        
        self.db.commit()
        
        return {
            'imported_count': len(created_copy_ids),
            'failed_count': failed_count,
            'created_copy_ids': created_copy_ids
        }
    
    def rollback_batch(self, batch_id: int) -> Dict:
        """
        Rollback committed batch.
        
        Deletes all inventory rows created by this batch.
        
        Returns:
            Dict with count of deleted rows
        """
        # Find all copies created by this batch
        copy_ids = self.db.cursor.execute(
            'SELECT instance_id FROM inventory WHERE batch_id = ?',
            (batch_id,)
        ).fetchall()
        
        deleted_count = len(copy_ids)
        
        # Delete copies
        self.db.cursor.execute(
            'DELETE FROM inventory WHERE batch_id = ?',
            (batch_id,)
        )
        
        # Update batch status
        self.db.cursor.execute(
            '''UPDATE import_batches SET status = 'rolled_back', rolled_back_at = CURRENT_TIMESTAMP
               WHERE batch_id = ?''',
            (batch_id,)
        )
        
        self.db.commit()
        
        return {
            'deleted_count': deleted_count
        }
