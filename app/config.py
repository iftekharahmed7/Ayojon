"""App settings. Values come from environment variables (see .env.example)."""
import os


def _database_uri():
    """Read DATABASE_URL.

    Render gives 'postgres://...'. SQLAlchemy needs 'postgresql+psycopg2://...'
    (the psycopg2 driver is the one listed in requirements.txt).
    """
    url = os.environ.get("DATABASE_URL", "").strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg2://" + url[len(prefix):]
    return url or None


DEV_SECRET_KEY = "dev-secret-change-me"


class Config:
    # True on Render (it sets RENDER=true) or when APP_ENV=production.
    IS_PRODUCTION = bool(os.environ.get("RENDER")) or os.environ.get("APP_ENV") == "production"
    # A public demo of the project, for example on Render: DEMO_SITE=1 adds the demo vendors, their photos
    # and the DEMO payment page. A real site for customers must not set it.
    DEMO_SITE = os.environ.get("DEMO_SITE") == "1"
    TRUST_PROXY = IS_PRODUCTION or os.environ.get("TRUST_PROXY") == "1"

    SECRET_KEY = os.environ.get("SECRET_KEY") or DEV_SECRET_KEY

    # Left empty here -> create_app() falls back to SQLite in the instance folder.
    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Uploads. Empty -> create_app() uses instance/uploads.
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER") or None
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024      # whole request
    MAX_PHOTO_BYTES = 5 * 1024 * 1024          # one photo
    MAX_PORTFOLIO_PHOTOS = 12                  # free plan
    MAX_PORTFOLIO_PHOTOS_STANDARD = 30         # Module 3 vendor plans
    MAX_PORTFOLIO_PHOTOS_PREMIUM = 60

    # ----- Module 3 / Module 4: outside services. Every one is optional; the site works without them.
    # Gmail through Flask-Mail. Use a Gmail address and a Google "app password" (not the normal password).
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "smtp.gmail.com")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "1") == "1"
    MAIL_USE_SSL = os.environ.get("MAIL_USE_SSL", "0") == "1"
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME") or None
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD") or None
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER") or MAIL_USERNAME
    # Site address used for links inside emails sent outside a web request (the daily reminders).
    SITE_URL = (os.environ.get("SITE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "http://127.0.0.1:5000").rstrip("/")
    AUTO_DAILY_REMINDERS = True                # send due reminders once a day without a cron job
    # Emails and calendar updates run in a background thread after the database is saved,
    # so pages stay fast. Tests switch this off to wait for them.
    BACKGROUND_TASKS = True

    # Google sign-in for Calendar Sync (Google Cloud console > Credentials > OAuth client, "Web application").
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID") or None
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET") or None
    GOOGLE_REDIRECT_URI = os.environ.get("GOOGLE_REDIRECT_URI") or None   # empty = built from the site address

    # Google Maps JavaScript API. Empty = the free OpenStreetMap map (Leaflet) is used instead.
    GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY") or None
    GOOGLE_MAPS_MAP_ID = os.environ.get("GOOGLE_MAPS_MAP_ID") or "DEMO_MAP_ID"

    # bKash sandbox: BKASH_USERNAME, BKASH_PASSWORD, BKASH_APP_KEY, BKASH_APP_SECRET, BKASH_BASE_URL
    # (read in app/api/bkash.py). Without them, development shows a clearly marked demo payment page.
    ALLOW_DEMO_PAYMENTS = not IS_PRODUCTION or DEMO_SITE

    # Cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_PRODUCTION
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = IS_PRODUCTION

    WTF_CSRF_TIME_LIMIT = None  # token lasts as long as the session
