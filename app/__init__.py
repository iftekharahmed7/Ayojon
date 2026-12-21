"""Ayojon - wedding planning and vendor marketplace.

create_app() builds the Flask app: settings, database, login, blueprints.
"""
import os

from flask import Flask, flash, jsonify, make_response, redirect, render_template, request, url_for
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import constants as c
from . import utils
from .config import DEV_SECRET_KEY, Config
from .extensions import csrf, db, login_manager, mail, migrate


@event.listens_for(Engine, "connect")
def _sqlite_foreign_keys(dbapi_connection, _record):
    """SQLite ignores foreign keys unless asked. PostgreSQL always checks them."""
    if type(dbapi_connection).__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    if app.config["IS_PRODUCTION"] and app.config["SECRET_KEY"] == DEV_SECRET_KEY:
        raise RuntimeError("Set the SECRET_KEY environment variable before running in production.")

    os.makedirs(app.instance_path, exist_ok=True)
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(app.instance_path, "ayojon.db")
    if not app.config.get("UPLOAD_FOLDER"):
        app.config["UPLOAD_FOLDER"] = os.path.join(app.instance_path, "uploads")
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    if app.config["TRUST_PROXY"]:
        # Render sits in front of the app as a proxy. This makes links such as the
        # family schedule link come out as https://your-site instead of http://.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    login_manager.init_app(app)
    mail.init_app(app)                         # Module 3 / Module 4: Gmail

    from . import models  # noqa: F401  (registers the tables)
    # Module 3 tables in their own files: plans, reviews, emails and reminders, Google Calendar
    from . import calendar_models, notify_models, plan_models, review_models  # noqa: F401
    _setup_login(app)
    _register_blueprints(app)
    from .services.quote_booking_sync import register_quote_booking_sync
    register_quote_booking_sync()
    # Module 3, member 2: booking notifications (after the sync above, so deposits are known),
    # and Google Calendar updates after a change is saved.
    from .services import calendar_watch, notification_events  # noqa: F401
    notification_events.register()
    _register_template_helpers(app)
    _register_error_pages(app)

    from .cli import register_cli
    register_cli(app)

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    return app


def _setup_login(app):
    from .models import User

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        # A deactivated account is logged out on its next request.
        return user if user is not None and user.active else None

    @login_manager.unauthorized_handler
    def unauthorized():
        if utils.is_htmx():
            response = make_response("", 401)
            response.headers["HX-Redirect"] = url_for("auth.login")
            return response
        flash("Please log in to continue.", "warning")
        next_url = request.full_path.rstrip("?") if request.method == "GET" else None
        return redirect(url_for("auth.login", next=next_url))


def _register_blueprints(app):
    from .admin import bp as admin_bp
    from .api import bp as api_bp
    from .auth import bp as auth_bp
    from .couple import bp as couple_bp
    from .main import bp as main_bp
    from .vendor import bp as vendor_bp
    from .push import bp as push_bp, sw_bp as push_sw_bp
    from .notifications import bp as notifications_bp
    from .payments_demo import bp as payments_demo_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(vendor_bp)
    app.register_blueprint(couple_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(push_bp)
    app.register_blueprint(push_sw_bp)
    app.register_blueprint(notifications_bp)        # Module 3: notifications page
    app.register_blueprint(payments_demo_bp)        # Module 4: demo payment page (development only)
    csrf.exempt(api_bp)  # the API uses a token header, not cookies, so it needs no CSRF token


def _register_template_helpers(app):
    app.add_template_filter(utils.format_bdt, "bdt")
    app.add_template_filter(utils.format_date, "datefmt")
    app.add_template_filter(utils.format_time, "timefmt")
    app.add_template_filter(utils.format_datetime, "datetimefmt")

    @app.context_processor
    def inject_globals():
        return {
            "site_name": c.SITE_NAME,
            "CITIES": c.CITIES,
            "CITY_OPTIONS": [(city, city) for city in c.CITIES],
            "TRADITIONS": c.TRADITIONS,
            "TRADITION_LABELS": c.TRADITION_LABELS,
            "GUEST_GROUPS": c.GUEST_GROUPS,
            "today": utils.today_bd(),
        }


def _register_error_pages(app):
    def page(code, title, message):
        def handler(_error):
            if code == 500:
                db.session.rollback()
            if request.path.startswith("/api/"):
                return jsonify(error=message), code
            return render_template("error.html", code=code, title=title, message=message), code
        app.register_error_handler(code, handler)

    page(403, "Not allowed", "Your account does not have access to this page.")
    page(404, "Page not found", "We could not find the page you asked for.")
    page(413, "File too large", "The upload is too large. Each photo can be up to 5 MB.")
    page(500, "Something went wrong", "An error happened on our side. Please try again.")

    @app.errorhandler(HTTPException)
    def other_http_errors(error):
        """Any other HTTP error (405, 400...): JSON for the API, the default page otherwise."""
        if request.path.startswith("/api/"):
            return jsonify(error=error.description), error.code
        return error
