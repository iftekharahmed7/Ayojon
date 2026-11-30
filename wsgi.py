"""Entry point.

Local:  `python wsgi.py`  or  `flask run`.  Both use FLASK_RUN_PORT from the .flaskenv file
(the last four digits of the student ID).
Server: `gunicorn wsgi:app`.
"""
import os

from flask.cli import load_dotenv

from app import create_app

load_dotenv()  # reads .flaskenv and .env
app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("FLASK_RUN_PORT", "1225")))
