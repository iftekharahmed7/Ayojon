"""Vendor area: application for verification (common workflow 1) and
Module 1, feature 1 - Vendor Profile & Package Management."""
from flask import Blueprint, abort, redirect, request, url_for
from flask_login import current_user

from .. import constants as c
from ..extensions import login_manager

bp = Blueprint("vendor", __name__, url_prefix="/vendor")

# Pages a vendor can open before an admin has approved them.
OPEN_BEFORE_APPROVAL = {"vendor.home", "vendor.apply_business", "vendor.apply_verify"}


@bp.before_request
def vendors_only():
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if not current_user.is_vendor:
        abort(403)
    if request.endpoint in OPEN_BEFORE_APPROVAL:
        return None
    profile = current_user.vendor_profile
    if profile is None or profile.status != c.STATUS_APPROVED:
        return redirect(url_for("vendor.home"))
    return None


from . import bookings, quote_requests, routes  # noqa: E402,F401
from . import plans  # noqa: E402,F401  (Module 3: Vendor Plans & Featured Listings, reviews page)
from . import vendor_google_sync
