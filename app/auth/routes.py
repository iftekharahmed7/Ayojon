from flask import abort, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_user, logout_user
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from .. import constants as c
from ..extensions import db
from ..models import User
from ..utils import clean, home_for, is_safe_next, is_valid_email, log_activity, normalise_phone
from . import bp

MIN_PASSWORD_LENGTH = 8
# Checked when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def check_login(email, password, admin_only=False):
    """Returns (user, None) when the login is correct, else (None, error message)."""
    user = User.query.filter_by(email=email).first()
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        return None, "Invalid email or password."
    if not user.check_password(password):
        return None, "Invalid email or password."
    # Admins use the admin login page; everyone else uses the normal one.
    if user.is_admin != admin_only:
        return None, "Invalid email or password."
    if not user.active:
        return None, "This account has been deactivated. Please contact support."
    return user, None


@bp.route("/register")
def register():
    """Step 0: choose Couple or Vendor."""
    if current_user.is_authenticated:
        return redirect(home_for(current_user))
    return render_template("auth/register.html")


@bp.route("/register/<role>", methods=["GET", "POST"])
def register_role(role):
    if role not in (c.ROLE_COUPLE, c.ROLE_VENDOR):
        abort(404)
    if current_user.is_authenticated:
        return redirect(home_for(current_user))

    form, errors = {}, {}
    if request.method == "POST":
        name = clean(request.form.get("name"), 120)
        email = clean(request.form.get("email"), 255).lower()
        phone = normalise_phone(request.form.get("phone"))
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""
        form = {"name": name, "email": email, "phone": request.form.get("phone", "")}

        if len(name) < 2:
            errors["name"] = "Enter your full name."
        if not is_valid_email(email):
            errors["email"] = "Enter a valid email address."
        elif User.query.filter_by(email=email).first() is not None:
            errors["email"] = "This email is already registered. Try logging in."
        if phone is None:
            errors["phone"] = "Enter a valid phone number, for example 01712345678."
        if len(password) < MIN_PASSWORD_LENGTH:
            errors["password"] = f"Use at least {MIN_PASSWORD_LENGTH} characters."
        elif len(password) > 128:
            errors["password"] = "Use at most 128 characters."
        elif password != confirm:
            errors["confirm_password"] = "The two passwords do not match."

        if not errors:
            user = User(name=name, email=email, phone=phone, role=role)
            user.set_password(password)
            db.session.add(user)
            try:
                db.session.flush()
                log_activity("user.registered", f"{role}: {email}", user=user)
                db.session.commit()
            except IntegrityError:
                # Two sign-ups with the same email at the same moment.
                db.session.rollback()
                errors["email"] = "This email is already registered. Try logging in."
            else:
                session.clear()
                login_user(user)
                if role == c.ROLE_VENDOR:
                    flash("Account created. Now tell us about your business.", "success")
                    return redirect(url_for("vendor.apply_business"))
                flash("Account created. Set up your wedding project to begin.", "success")
                return redirect(url_for("couple.project_new"))

    return render_template("auth/register_form.html", role=role, form=form, errors=errors)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(home_for(current_user))

    next_url = request.values.get("next", "")
    email, error = "", None
    if request.method == "POST":
        email = clean(request.form.get("email"), 255).lower()
        user, error = check_login(email, request.form.get("password") or "")
        if user is not None:
            session.clear()
            login_user(user, remember=bool(request.form.get("remember")))
            return redirect(next_url if is_safe_next(next_url) else home_for(user))

    return render_template("auth/login.html", email=email, error=error, next_url=next_url)


@bp.route("/logout", methods=["POST"])
def logout():
    logout_user()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("main.home"))
