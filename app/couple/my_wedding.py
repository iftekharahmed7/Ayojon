"""My Wedding: automatically includes booked vendors and saved vendors."""

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..api.search import visible_vendor
from ..extensions import db
from ..models import Booking, ShortlistItem
from ..utils import is_safe_next
from . import bp, current_project


def _back():
    target = request.form.get("next", "")
    return redirect(target if is_safe_next(target) else url_for("couple.my_wedding"))


@bp.route("/my-wedding")
def my_wedding():
    project = current_project()

    # Vendors with confirmed or completed financial bookings.
    bookings = (
        Booking.query
        .filter(
            Booking.project_id == project.id,
            Booking.status.in_(["confirmed", "completed"]),
        )
        .order_by(Booking.created_at.desc())
        .all()
    )

    booked_vendor_ids = {booking.vendor_id for booking in bookings}

    booked_groups = {}
    for booking in bookings:
        vendor = booking.vendor
        if vendor is not None:
            booked_groups.setdefault(
                booking.category.name, []
            ).append(booking)

    # Preserve manually saved vendors, without displaying duplicates.
    items = (
        ShortlistItem.query
        .filter_by(user_id=current_user.id)
        .order_by(ShortlistItem.created_at, ShortlistItem.id)
        .all()
    )

    saved_groups = {}
    for item in items:
        if item.vendor_id in booked_vendor_ids:
            continue

        vendor = visible_vendor(item.vendor_id)
        if vendor is not None:
            saved_groups.setdefault(
                vendor.category.name, []
            ).append(vendor)

    total = len(booked_vendor_ids) + sum(
        len(group) for group in saved_groups.values()
    )

    return render_template(
        "couple/my_wedding.html",
        project=project,
        booked_groups=sorted(booked_groups.items()),
        saved_groups=sorted(saved_groups.items()),
        booked_total=len(booked_vendor_ids),
        total=total,
    )


@bp.route("/my-wedding/add/<int:vendor_id>", methods=["POST"])
def my_wedding_add(vendor_id):
    vendor = visible_vendor(vendor_id)
    if vendor is None:
        flash("This vendor is not available any more.", "warning")
        return _back()

    if ShortlistItem.query.filter_by(
        user_id=current_user.id, vendor_id=vendor.id
    ).first() is None:
        db.session.add(ShortlistItem(user_id=current_user.id, vendor=vendor))
        db.session.commit()

    flash(f"{vendor.business_name} added to My Wedding.", "success")
    return _back()


@bp.route("/my-wedding/remove/<int:vendor_id>", methods=["POST"])
def my_wedding_remove(vendor_id):
    item = ShortlistItem.query.filter_by(
        user_id=current_user.id, vendor_id=vendor_id
    ).first()

    if item is not None:
        name = item.vendor.business_name
        db.session.delete(item)
        db.session.commit()
        flash(f"{name} removed from My Wedding.", "success")

    return _back()
