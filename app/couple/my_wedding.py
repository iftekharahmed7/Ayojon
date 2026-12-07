"""Module 2, feature 1: "My Wedding", the vendors a couple saved while searching."""
from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..api.search import visible_vendor
from ..extensions import db
from ..models import ShortlistItem
from ..utils import is_safe_next
from . import bp, current_project


def _back():
    """Back to the page the button was on."""
    target = request.form.get("next", "")
    return redirect(target if is_safe_next(target) else url_for("couple.my_wedding"))


@bp.route("/my-wedding")
def my_wedding():
    items = (ShortlistItem.query.filter_by(user_id=current_user.id)
             .order_by(ShortlistItem.created_at, ShortlistItem.id).all())
    groups = {}
    for item in items:
        vendor = visible_vendor(item.vendor_id)      # hides vendors that are no longer approved
        if vendor is not None:
            groups.setdefault(vendor.category.name, []).append(vendor)
    return render_template("couple/my_wedding.html", project=current_project(),
                           groups=sorted(groups.items()), total=sum(len(group) for group in groups.values()))


@bp.route("/my-wedding/add/<int:vendor_id>", methods=["POST"])
def my_wedding_add(vendor_id):
    vendor = visible_vendor(vendor_id)
    if vendor is None:
        flash("This vendor is not available any more.", "warning")
        return _back()
    if ShortlistItem.query.filter_by(user_id=current_user.id, vendor_id=vendor.id).first() is None:
        db.session.add(ShortlistItem(user_id=current_user.id, vendor=vendor))
        db.session.commit()
    flash(f"{vendor.business_name} added to My Wedding.", "success")
    return _back()


@bp.route("/my-wedding/remove/<int:vendor_id>", methods=["POST"])
def my_wedding_remove(vendor_id):
    item = ShortlistItem.query.filter_by(user_id=current_user.id, vendor_id=vendor_id).first()
    if item is not None:
        name = item.vendor.business_name
        db.session.delete(item)
        db.session.commit()
        flash(f"{name} removed from My Wedding.", "success")
    return _back()
