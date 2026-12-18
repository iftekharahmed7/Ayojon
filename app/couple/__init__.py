"""Couple area - Module 1 (features 2, 3 and 4) and Module 2.

One file per feature so each teammate can work without touching the others:
    project.py             1.2 Wedding Project Setup & Auto Checklist (project part + dashboard)
    checklist.py           1.2 Wedding Project Setup & Auto Checklist (checklist part)
    guests.py              1.3 Guest List Management
    ceremonies.py          1.4 Ceremony Templates & Timeline
    my_wedding.py          2.1 Vendor Search & Discovery: the saved vendors
    builder.py             2.2 Custom Package Builder
    package_comparison.py  2.3 Package Comparison
    chat.py                2.4 AI Wedding Chatbot
"""
from flask import Blueprint, abort, flash, redirect, request, url_for
from flask_login import current_user

from ..extensions import login_manager

bp = Blueprint("couple", __name__, url_prefix="/couple")


@bp.before_request
def couples_only():
    if request.endpoint == 'couple.bkash_callback':
        return None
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


# Every file with pages must be listed here, or its pages do not exist.
from . import builder, ceremonies, chat, checklist, guests, my_wedding, package_comparison, bookings, budget, project, quote_requests, payments  # noqa: E402,F401
