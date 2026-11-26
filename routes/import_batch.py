"""Import batch endpoints for handling CSV imports with duplicate detection."""
import csv
import io
import json
from datetime import datetime
from decimal import Decimal
from functools import wraps

from flask import Blueprint, render_template, request, jsonify, redirect, url_for, flash
from werkzeug.exceptions import BadRequest, Forbidden

from db.db_manager import CardDB
from services.batch_importer import BatchImporter, BatchParseError
from services.card_fetcher import ScryfallCardAccess

import_bp = Blueprint('import', __name__, url_prefix='/admin/import')


def admin_required(f):
    """Decorator: Require admin role for import endpoints."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        from flask import session
        if not session.get('is_admin'):
            raise Forbidden("Admin access required")
        return f(*args, **kwargs)
    return decorated_function


@import_bp.route('/batch', methods=['GET'])
@admin_required
def import_batch_form():
    """Show batch import form."""
    db = CardDB()
    try:
        locations = db.cursor.execute(
            'SELECT location_id, name FROM locations ORDER BY name'
        ).fetchall()
        return render_template(
            'admin/import-batch.html',
            locations=locations
        )
    finally:
        db.close()


@import_bp.route('/batch', methods=['POST'])
@admin_required
def import_batch_upload():
    """
    Process CSV file upload.
    
    Returns: JSON with batch_id and preview of rows to be imported.
    """
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    
    file = request.files['file']
    if not file or file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    # Read file content
    content = file.read()
    if not content:
        return jsonify({'error': 'File is empty'}), 400
    
    # Determine import type and parse
    import_type = request.form.get('import_type', 'manabox_csv')
    destination_location_id = int(request.form.get('location_id', 5))  # Default to location 5 (unsorted)
    
    db = CardDB()
    try:
        importer = BatchImporter(db, ScryfallCardAccess())
        
        # Parse and create batch
        batch_id, fingerprint, preview = importer.parse_and_preview(
            content=content,
            file_name=file.filename,
            import_type=import_type,
            destination_location_id=destination_location_id
        )
        
        return jsonify({
            'success': True,
            'batch_id': batch_id,
            'fingerprint': fingerprint,
            'row_count': len(preview),
            'preview': preview
        })
    
    except BatchParseError as e:
        return jsonify({'error': str(e)}), 400
    finally:
        db.close()


@import_bp.route('/batch/<int:batch_id>/review', methods=['GET'])
@admin_required
def import_batch_review(batch_id):
    """View batch review page with rows and status."""
    db = CardDB()
    try:
        # Get batch
        batch = db.cursor.execute(
            '''SELECT batch_id, source_file_name, status, row_count, imported_count, error_count
               FROM import_batches WHERE batch_id = ?''',
            (batch_id,)
        ).fetchone()
        
        if not batch:
            return jsonify({'error': 'Batch not found'}), 404
        
        # Get rows
        rows = db.cursor.execute(
            '''SELECT row_id, source_row_number, scryfall_id, quantity, finish, condition,
                      status, error_message, copy_id
               FROM import_rows WHERE batch_id = ? ORDER BY source_row_number''',
            (batch_id,)
        ).fetchall()
        
        return render_template(
            'admin/import-review.html',
            batch=batch,
            rows=[dict(r) for r in rows]
        )
    
    finally:
        db.close()


@import_bp.route('/batch/<int:batch_id>/resolve/<int:row_id>', methods=['GET'])
@admin_required
def import_resolve_row(batch_id, row_id):
    """Get resolution options for ambiguous row."""
    db = CardDB()
    try:
        row = db.cursor.execute(
            'SELECT scryfall_id, quantity, finish, condition FROM import_rows WHERE row_id = ? AND batch_id = ?',
            (row_id, batch_id)
        ).fetchone()
        
        if not row:
            return jsonify({'error': 'Row not found'}), 404
        
        importer = BatchImporter(db, ScryfallCardAccess())
        options = importer.get_resolution_options(
            scryfall_id=row['scryfall_id'],
            finish=row['finish'],
            condition=row['condition'],
            quantity=row['quantity']
        )
        
        return jsonify({
            'row_id': row_id,
            'options': options
        })
    
    finally:
        db.close()


@import_bp.route('/batch/<int:batch_id>/resolve/<int:row_id>', methods=['POST'])
@admin_required
def import_resolve_update(batch_id, row_id):
    """Update row with resolved values."""
    data = request.get_json()
    resolved_scryfall_id = data.get('resolved_scryfall_id')
    
    db = CardDB()
    try:
        db.cursor.execute(
            '''UPDATE import_rows SET status = 'committed', resolved_scryfall_id = ?, resolved_at = CURRENT_TIMESTAMP
               WHERE row_id = ? AND batch_id = ?''',
            (resolved_scryfall_id, row_id, batch_id)
        )
        db.commit()
        
        return jsonify({'success': True})
    
    finally:
        db.close()


@import_bp.route('/batch/<int:batch_id>/commit', methods=['POST'])
@admin_required
def import_batch_commit(batch_id):
    """
    Commit batch to inventory.
    
    Creates actual inventory rows from import_rows.
    """
    db = CardDB()
    try:
        # Get batch
        batch = db.cursor.execute(
            'SELECT batch_id, destination_location_id, import_type FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        if not batch:
            return jsonify({'error': 'Batch not found'}), 404
        
        importer = BatchImporter(db, ScryfallCardAccess())
        
        # Commit batch
        result = importer.commit_batch(batch_id)
        
        flash(f'Successfully imported {result["imported_count"]} copies', 'success')
        
        return jsonify({
            'success': True,
            'imported_count': result['imported_count'],
            'failed_count': result['failed_count'],
            'created_copy_ids': result['created_copy_ids']
        })
    
    finally:
        db.close()


@import_bp.route('/batch/<int:batch_id>/rollback', methods=['POST'])
@admin_required
def import_batch_rollback(batch_id):
    """
    Rollback committed batch.
    
    Deletes all inventory rows created by this batch.
    """
    db = CardDB()
    try:
        # Get batch
        batch = db.cursor.execute(
            'SELECT batch_id, status FROM import_batches WHERE batch_id = ?',
            (batch_id,)
        ).fetchone()
        
        if not batch:
            return jsonify({'error': 'Batch not found'}), 404
        
        if batch['status'] != 'committed':
            return jsonify({'error': f'Batch status is {batch["status"]}, cannot rollback'}), 400
        
        importer = BatchImporter(db, ScryfallCardAccess())
        result = importer.rollback_batch(batch_id)
        
        flash(f'Rolled back batch, deleted {result["deleted_count"]} copies', 'info')
        
        return jsonify({
            'success': True,
            'deleted_count': result['deleted_count']
        })
    
    finally:
        db.close()


@import_bp.route('/batches', methods=['GET'])
@admin_required
def import_batches_list():
    """List all import batches."""
    db = CardDB()
    try:
        batches = db.cursor.execute(
            '''SELECT batch_id, source_file_name, import_type, status, row_count, imported_count, error_count, created_at
               FROM import_batches ORDER BY created_at DESC LIMIT 50'''
        ).fetchall()
        
        return render_template(
            'admin/import-batches-list.html',
            batches=[dict(b) for b in batches]
        )
    
    finally:
        db.close()
