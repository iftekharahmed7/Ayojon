"""Couple area - Module 1, features 2, 3 and 4.

One file per feature so each teammate can work without touching the others:
    project.py     Wedding Project Setup & Auto Checklist (project part + dashboard)
    checklist.py   Wedding Project Setup & Auto Checklist (checklist part)
    guests.py      Guest List Management
    ceremonies.py  Ceremony Templates & Timeline
"""
from flask import Blueprint, abort, flash, redirect, request, url_for
from flask_login import current_user

from ..extensions import login_manager

bp = Blueprint("couple", __name__, url_prefix="/couple")


@bp.before_request
def couples_only():
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if not current_user.is_couple:
        abort(403)
    # Every couple page needs a wedding project, so send new couples to the setup form first.
    if current_user.project is None and request.endpoint != "couple.project_new":
        flash("Set up your wedding project first.", "warning")
        return redirect(url_for("couple.project_new"))
    return None


def current_project():
    return current_user.project


from . import ceremonies, checklist, guests, package_comparison, project  # noqa: E402,F401
from . import ceremonies, chat, checklist, guests, project  # noqa: E402,F401
