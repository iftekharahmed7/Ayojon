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
    reviews.py             3   Verified Reviews & Ratings (member 1)
    calendar_sync.py       3   Calendar Sync & Reminders (member 2)
    planner.py             4   AI planner and vendor matching (Claude / OpenAI / Gemini)
    bkash_deposit.py       4   booking deposit through bKash
"""
from flask import Blueprint, abort, flash, redirect, request, url_for
from flask_login import current_user

from ..extensions import login_manager

bp = Blueprint("couple", __name__, url_prefix="/couple")

PAYMENT_CALLBACKS = {
    "couple.bkash_callback",
    "couple.sslcommerz_success", "couple.sslcommerz_fail", "couple.sslcommerz_cancel", "couple.sslcommerz_ipn",
    "couple.shurjopay_return", "couple.shurjopay_cancel",
}


@bp.before_request
def couples_only():
    # Payment gateways call these pages from their own servers or by a cross-site POST, so the couple's
    # login cookie is not sent. They check the payment with the gateway and never use the logged-in user.
    if request.endpoint in PAYMENT_CALLBACKS:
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
# Module 3 (reviews, calendar sync) and Module 4 (AI planner, bKash deposits)
from . import bkash_deposit, calendar_sync, planner, reviews  # noqa: E402,F401



from . import payment_history  # noqa: E402,F401
from . import payment_hold_pages  # noqa: E402,F401
from . import booking_deposit_pages  # noqa: E402,F401
