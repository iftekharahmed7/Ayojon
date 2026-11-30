"""REST API (JSON) for the Postman assignment.

    auth.py     POST /api/login  -> token
    vendor.py   Feature 01: Vendor Profile & Package Management
    wedding.py  Wedding Project Setup & Auto Checklist
    search.py   Vendor Search & Discovery with Maps
    builder.py  Custom Package Builder

Every request except login sends the header:  Authorization: Bearer <token>
"""
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from .. import constants as c
from ..extensions import db
from ..models import User

bp = Blueprint("api", __name__, url_prefix="/api")

TOKEN_MAX_AGE = 7 * 24 * 60 * 60  # tokens last 7 days


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="api-token")


def make_token(user):
    """A signed token that carries the user's id. It cannot be changed without the SECRET_KEY."""
    return _serializer().dumps({"user_id": user.id})


def user_from_token():
    """The user named by the Authorization header, or None."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        data = _serializer().loads(header[len("Bearer "):].strip(), max_age=TOKEN_MAX_AGE)
        user = db.session.get(User, int(data["user_id"]))
    except (BadSignature, KeyError, TypeError, ValueError):
        return None
    return user if user is not None and user.active else None


def error(message, status, **extra):
    return jsonify(error=message, **extra), status


def validation_error(errors):
    """400 with one message per wrong field."""
    return jsonify(error="Some fields are missing or not valid.", errors=errors), 400


def token_required(role):
    """Only a logged-in user with this role may call the route. The user is put in g.user."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = user_from_token()
            if user is None:
                return error("Log in first: send the header 'Authorization: Bearer <token>'.", 401)
            if user.role != role:
                return error(f"Only {role} accounts can use this endpoint.", 403)
            g.user = user
            return view(*args, **kwargs)
        return wrapped
    return decorator


def vendor_required(view):
    """An approved vendor. The vendor's business profile is put in g.profile."""
    @token_required(c.ROLE_VENDOR)
    @wraps(view)
    def wrapped(*args, **kwargs):
        profile = g.user.vendor_profile
        if profile is None or profile.status != c.STATUS_APPROVED:
            return error("Your business must be approved by an admin first.", 403)
        g.profile = profile
        return view(*args, **kwargs)
    return wrapped


def project_required(view):
    """A couple that has set up a wedding project. The project is put in g.project."""
    @token_required(c.ROLE_COUPLE)
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user.project is None:
            return error("Create your wedding project first: POST /api/project.", 404)
        g.project = g.user.project
        return view(*args, **kwargs)
    return wrapped


def json_body():
    """The JSON body as text values, so the same validation as the web forms can check it.

    Numbers become text (85000 -> "85000") and a list becomes one item per line.
    Returns None when the body is not a JSON object.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None
    form = {}
    for key, value in data.items():
        if value is None or isinstance(value, (dict, bool)):
            form[key] = ""
        elif isinstance(value, list):
            form[key] = "\n".join(str(item) for item in value)
        else:
            form[key] = str(value)
    return form


NO_JSON = "Send a JSON object in the body with the header 'Content-Type: application/json'."

from . import auth, builder, ceremonies, search, vendor, wedding  # noqa: E402,F401
