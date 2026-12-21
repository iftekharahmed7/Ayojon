"""Entry point.

Local:  `python wsgi.py`  or  `flask run`.  Both use FLASK_RUN_PORT from the .flaskenv file
(the last four digits of the student ID).
Server: `gunicorn wsgi:app`.
"""
import os

from flask.cli import load_dotenv

# Read .flaskenv and .env first: app/config.py reads the settings (email, Google, bKash...)
# when the app package is imported.
load_dotenv()

from app import create_app  # noqa: E402

app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("FLASK_RUN_PORT", "1225")))
