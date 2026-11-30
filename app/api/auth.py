"""Login for the API."""
from flask import jsonify

from ..auth.routes import check_login
from ..utils import clean
from . import NO_JSON, bp, error, json_body, make_token


@bp.route("/login", methods=["POST"])
def login():
    """Check the email and password and give back a token for the other endpoints."""
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    email = clean(form.get("email"), 255).lower()
    user, message = check_login(email, form.get("password", ""))
    if user is None:
        return error(message, 401)
    return jsonify(
        token=make_token(user),
        user={"id": user.id, "name": user.name, "email": user.email, "role": user.role},
    )
