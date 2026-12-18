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
    TRUST_PROXY = IS_PRODUCTION or os.environ.get("TRUST_PROXY") == "1"

    SECRET_KEY = os.environ.get("SECRET_KEY") or DEV_SECRET_KEY

    # Left empty here -> create_app() falls back to SQLite in the instance folder.
    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Uploads. Empty -> create_app() uses instance/uploads.
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER") or None
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024      # whole request
    MAX_PHOTO_BYTES = 5 * 1024 * 1024          # one photo
    MAX_PORTFOLIO_PHOTOS = 12

    # Cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_PRODUCTION
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = IS_PRODUCTION

    WTF_CSRF_TIME_LIMIT = None  # token lasts as long as the session
