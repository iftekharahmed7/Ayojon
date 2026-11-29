from pathlib import Path
from flask import Flask
from .extensions import db, login_manager, csrf
from config import Config

def create_app(config_object=Config):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from . import models  # register tables
    from .routes.auth import bp as auth_bp
    from .routes.guests import bp as guests_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(guests_bp)

    @app.get("/")
    def home():
        from flask_login import current_user
        from flask import redirect, url_for
        return redirect(url_for("guests.index") if current_user.is_authenticated
                        else url_for("auth.login"))

    @app.cli.command("init-db")
    def init_db():
        """Create tables for the local SQLite database."""
        db.create_all()
        print("Database tables created.")

    @app.errorhandler(403)
    def forbidden(error):
        return "You do not have permission to access this page.", 403

    @app.errorhandler(404)
    def not_found(error):
        return "The requested guest record was not found.", 404

    return app
