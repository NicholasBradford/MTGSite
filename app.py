import os, logging, secrets
from flask import Flask, render_template, send_from_directory
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import timedelta


# Import your blueprints
from routes.index import main_bp
from routes.inventory import inventory_bp
from routes.card_adder import adder_bp
from routes.trade_binder import trade_bp
from routes.authentication import authentication_bp
from routes.admin import admin_bp
from routes.sets import sets_bp
from routes.card_sorting import sorter_bp
from routes.edh import edh_bp
from routes.collection import collection_bp
from routes.markets import markets_bp
from routes.import_batch import import_bp

# Import your database manager to load users
from db.db_manager import CardDB, get_db, close_db
from db.user_manager import User
from dotenv import load_dotenv
load_dotenv()

from services.app_settings import settings_manager

settings_manager.load_initial()

if not os.path.exists("logs"):
    os.makedirs("logs")

app = Flask(__name__)

app.extensions["settings_manager"] = settings_manager

# if os.path.exists('/var/data'):
#     IMAGE_FOLDER = '/var/data'
# else:
# This 'or' chain ensures IMAGE_FOLDER is NEVER None
IMAGE_FOLDER = os.environ.get('IMAGE_PATH') or os.path.join(app.root_path, 'static', 'images')
app.config['IMAGE_PATH'] = IMAGE_FOLDER

startup_db = CardDB()
try:
    startup_db.create_tables()
    startup_db.commit()
    
    # Run any pending migrations
    migration_result = startup_db.run_pending_migrations(dry_run=False, verbose=True)
    if migration_result.get("errors"):
        logger.warning(f"Migration errors occurred: {migration_result['errors']}")
    
    # Verify migration success
    verification = startup_db.verify_migrations(verbose=False)
    if not verification.get("passed"):
        logger.warning(f"Migration verification failed: {verification}")
    
    # Initialize locations (including Intake location if added by migration)
    startup_db.initialize_locations()
    
finally:
    startup_db.close()


    
logging.basicConfig(filename="logs/app.log", level=logging.INFO)
logger = logging.getLogger(__name__)
app.config['REMEMBER_COOKIE_DURATION'] = timedelta(days=30)

# 1. Configuration
# secret_key is required for session cookies to be encrypted
secret_key = os.environ.get('SECRET_KEY')
if not secret_key:
    secret_key = secrets.token_hex(32)
    logger.warning("SECRET_KEY not set; using ephemeral key for this process.")

app.secret_key = secret_key
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['REMEMBER_COOKIE_HTTPONLY'] = True
app.config['REMEMBER_COOKIE_SAMESITE'] = 'Lax'
app.config['WTF_CSRF_HEADERS'] = ['X-CSRFToken', 'X-CSRF-Token', 'X-CSFToken']

# 1b. CSRF Protection
csrf = CSRFProtect(app)
app.teardown_appcontext(close_db)

# 2. Flask-Login Setup
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'authentication.login' # Redirects here if @login_required is triggered

# 3. User Model for Session Management


@login_manager.user_loader
def load_user(user_id):
    """How Flask-Login finds a user in the DB by their ID."""
    manager = get_db()
    user_data = manager.cursor.execute(
        "SELECT user_id, username, role FROM users WHERE user_id = ?", (user_id,)
    ).fetchone()

    if user_data:
        return User(user_data['user_id'], user_data['username'], user_data['role'])

    return None


# 4. Blueprint Registration
app.register_blueprint(main_bp)
app.register_blueprint(inventory_bp)
app.register_blueprint(adder_bp)
app.register_blueprint(trade_bp)
app.register_blueprint(authentication_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(sets_bp)
app.register_blueprint(sorter_bp)
app.register_blueprint(edh_bp)
app.register_blueprint(collection_bp)
app.register_blueprint(markets_bp)
app.register_blueprint(import_bp)


# Error handlers
@app.errorhandler(404)
def page_not_found(e):
    logger.error(f"404 Error: {e}")
    return render_template('404.html'), 404

@app.errorhandler(500)
def internal_server_error(e):
    logger.error(f"500 Error: {e}")
    return render_template('500.html'), 500

@app.route('/var/data/<path:filename>')
def serve_card_image(filename):
    return send_from_directory(IMAGE_FOLDER, filename)

@app.before_request
def reload_settings_if_needed():
    settings_manager.reload_if_changed()

@app.context_processor
def inject_site_settings():
    def feature_enabled(name):
        return settings_manager.feature_enabled(name)

    def site_setting(section, key, default=None):
        return settings_manager.get(section, key, default)

    return {
        "feature_enabled": feature_enabled,
        "site_setting": site_setting,
        "site_settings": settings_manager.all(),
        "site_settings_version": settings_manager.version(),
    }
    
if __name__ == '__main__':
    debug_enabled = os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true', 'yes', 'on')
    app.run(debug=debug_enabled)