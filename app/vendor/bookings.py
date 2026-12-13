"""Module 3, feature 4 (vendor side): the request list and the availability calendar.

Every page here is protected by vendors_only in app/vendor/__init__.py (an approved vendor).
The rules are in app/services/bookings.py.
"""
import calendar as calendar_lib
from datetime import date, timedelta

from flask import abort, flash, redirect, render_template, request, url_for

from .. import booking_models as b
from ..booking_models import BookingRequest
from ..extensions import db
from ..models import VendorBookedDate
from ..services import bookings as service
from ..utils import clean, clean_multiline, format_date, parse_date, today_bd
from . import bp
from .routes import my_profile

NOTE_MAX = 500


def _my_request_or_404(booking_id):
    booking = db.session.get(BookingRequest, booking_id)
    if booking is None or booking.vendor_id != my_profile().id:
        abort(404)      # also hides other vendors' requests
    return booking


# ----- the request list ---------------------------------------------------------------------------
@bp.route("/requests")
def booking_requests():
    """Booking requests in date order, with the buttons to answer them."""
    profile = my_profile()
    rows = service.requests_of_vendor(profile.id)
    today = today_bd()
    taken = {}      # pending requests whose date is no longer free
    for row in rows:
        if row.status == b.PENDING and not service.is_free(profile.id, row.service_date, ignore_id=row.id):
            taken[row.id] = True
    return render_template(
        "vendor/booking_requests.html", profile=profile, today=today, taken=taken,
        pending=[row for row in rows if row.status == b.PENDING],
        waiting=[row for row in rows if row.status == b.ALTERNATIVE],
        accepted=[row for row in rows if row.status == b.ACCEPTED],
        closed=[row for row in rows if row.status in (b.DECLINED, b.CANCELLED, b.COMPLETED)],
    )


def _answer(booking_id, action, success):
    booking = _my_request_or_404(booking_id)
    anchor = f"#request-{booking.id}"
    try:
        action(booking)
        flash(success, "success")
    except service.BookingError as problem:
        db.session.rollback()
        flash(problem.message, "warning")
    return redirect(url_for("vendor.booking_requests") + anchor)


@bp.route("/requests/<int:booking_id>/accept", methods=["POST"])
def booking_accept(booking_id):
    return _answer(booking_id, service.accept, "Request accepted. The date is now blocked on your calendar.")


@bp.route("/requests/<int:booking_id>/decline", methods=["POST"])
def booking_decline(booking_id):
    note = clean_multiline(request.form.get("note"), NOTE_MAX)
    return _answer(booking_id, lambda booking: service.decline(booking, note), "Request declined.")


@bp.route("/requests/<int:booking_id>/propose", methods=["POST"])
def booking_propose(booking_id):
    day = parse_date(request.form.get("date"))
    note = clean_multiline(request.form.get("note"), NOTE_MAX)
    return _answer(booking_id, lambda booking: service.propose_alternative(booking, day, note),
                   "Another date suggested. The couple will choose.")


@bp.route("/requests/<int:booking_id>/complete", methods=["POST"])
def booking_complete(booking_id):
    return _answer(booking_id, service.complete, "Booking marked as completed.")


@bp.route("/requests/<int:booking_id>/cancel", methods=["POST"])
def booking_cancel(booking_id):
    return _answer(booking_id, lambda booking: service.cancel(booking, "vendor"),
                   "Booking cancelled. The date is free again.")


# ----- the calendar -----------------------------------------------------------------------------------
@bp.route("/calendar", endpoint="calendar")
def availability_calendar():
    """A month grid: free dates, dates blocked by an accepted booking, dates you blocked yourself."""
    profile = my_profile()
    today = today_bd()
    year, month = service.clamp_month(request.args.get("month"), today)
    first = date(year, month, 1)
    last = date(year, month, calendar_lib.monthrange(year, month)[1])
    days = service.month_days(profile.id, first, last)
    weeks = calendar_lib.Calendar(firstweekday=6).monthdatescalendar(year, month)   # weeks start on Sunday
    previous_month = (first - timedelta(days=1)).replace(day=1)
    next_month = last + timedelta(days=1)
    return render_template(
        "vendor/calendar.html", profile=profile, today=today, first=first, weeks=weeks, days=days,
        previous_month=f"{previous_month:%Y-%m}", next_month=f"{next_month:%Y-%m}",
        this_month=f"{today:%Y-%m}",
        pending_total=BookingRequest.query.filter_by(vendor_id=profile.id, status=b.PENDING).count())


def _back_to(day):
    return redirect(url_for("vendor.calendar", month=f"{day:%Y-%m}"))


@bp.route("/calendar/block", methods=["POST"], endpoint="calendar_block")
def block_date():
    """The vendor marks a date as busy (a job outside Ayojon, a holiday)."""
    profile = my_profile()
    day = parse_date(request.form.get("date"))
    if day is None or day < today_bd():
        flash("Choose today or a later date.", "danger")
        return redirect(url_for("vendor.calendar"))
    if not service.is_free(profile.id, day):
        flash(f"{format_date(day)} is already booked.", "warning")
    else:
        db.session.add(VendorBookedDate(vendor=profile, date=day))
        db.session.commit()
        flash(f"{format_date(day)} marked as busy.", "success")
    return _back_to(day)


@bp.route("/calendar/unblock/<int:booked_id>", methods=["POST"], endpoint="calendar_unblock")
def unblock_date(booked_id):
    """Free a date the vendor blocked. A date held by an accepted booking is freed by cancelling it."""
    profile = my_profile()
    row = db.session.get(VendorBookedDate, booked_id)
    if row is None or row.vendor_id != profile.id:
        abort(404)
    day = row.date
    if service.holding_booking(profile.id, day) is not None:
        flash(f"{format_date(day)} belongs to an accepted booking. Cancel the booking to free the date.", "warning")
        return _back_to(day)
    db.session.delete(row)
    db.session.commit()
    flash(f"{format_date(day)} is free again.", "success")
    return _back_to(day)
