from flask import abort, flash, redirect, render_template, request, url_for

from .. import booking_models as b
from ..api.search import visible_vendor
from ..booking_models import BookingRequest
from ..extensions import db
from ..models import Package, Booking
from ..review_models import Review
from ..services import bookings as service
from ..utils import clean_multiline, format_bdt, parse_date, parse_int, today_bd
from . import bp, current_project


def _my_booking_or_404(booking_id):
    booking = db.session.get(BookingRequest, booking_id)
    if booking is None or booking.project_id != current_project().id:
        abort(404)
    return booking


@bp.route("/bookings")
def bookings():
    rows = service.requests_of_project(current_project().id)

    request_ids = [row.id for row in rows]

    financial_rows = (
        Booking.query.filter(
            Booking.booking_request_id.in_(request_ids)
        ).all()
        if request_ids else []
    )

    financial_bookings = {
        row.booking_request_id: row
        for row in financial_rows
    }

    return render_template(
        "couple/bookings.html",
        project=current_project(),
        today=today_bd(),
        waiting_for_you=[
            row for row in rows if row.status == b.ALTERNATIVE
        ],
        open_rows=[
            row for row in rows if row.status in (b.PENDING, b.ACCEPTED)
        ],
        closed_rows=[
            row for row in rows
            if row.status in (b.DECLINED, b.CANCELLED, b.COMPLETED)
        ],
        financial_bookings=financial_bookings,
        # Module 3, Verified Reviews & Ratings: the review of each completed booking
        reviews={review.booking_request_id: review for review in
                 Review.query.filter(Review.booking_request_id.in_(request_ids)).all()} if request_ids else {},
    )


@bp.route("/bookings/new", methods=["GET", "POST"])
def booking_new():
    """Create a booking request from a vendor's page."""
    project = current_project()
    vendor_id = parse_int(request.values.get("vendor_id"))
    vendor = visible_vendor(vendor_id) if vendor_id is not None else None

    if vendor is None:
        flash(
            "Choose a vendor first. That vendor is not available for booking requests.",
            "warning",
        )
        return redirect(url_for("main.vendors"))

    package_id = parse_int(request.values.get("package"))
    package = db.session.get(Package, package_id) if package_id is not None else None

    if package is not None and package.vendor_id != vendor.id:
        package = None

    errors = {}

    if request.method == "POST":
        day = parse_date(request.form.get("date"))
        guests = parse_int(request.form.get("guests"))
        message = clean_multiline(
            request.form.get("message"),
            service.MAX_MESSAGE + 1,
        )

        form = {
            "date": request.form.get("date", ""),
            "guests": request.form.get("guests", ""),
            "message": message,
            "package": request.form.get("package", ""),
        }

        try:
            service.create_request(project, vendor, day, guests, message, package)
        except service.BookingError as problem:
            errors[problem.field or "form"] = problem.message
        else:
            flash(
                f"Request sent to {vendor.business_name}. You will see their answer here.",
                "success",
            )
            return redirect(url_for("couple.bookings"))

    else:
        form = {
            "date": request.args.get("date") or project.wedding_date.isoformat(),
            "guests": str(project.expected_guest_count),
            "message": "",
            "package": str(package.id) if package is not None else "",
        }

    package_options = [
        (
            row.id,
            f"{row.name} - {format_bdt(row.price)}"
            f"{' per guest' if row.price_per_guest else ''}",
        )
        for row in vendor.packages
    ]

    return render_template(
        "couple/booking_form.html",
        project=project,
        vendor=vendor,
        form=form,
        errors=errors,
        today=today_bd(),
        max_message=service.MAX_MESSAGE,
        package_options=package_options,
    )


def _act(booking_id, action, success):
    booking = _my_booking_or_404(booking_id)

    try:
        action(booking)
        flash(success, "success")
    except service.BookingError as problem:
        db.session.rollback()
        flash(problem.message, "warning")

    return redirect(url_for("couple.bookings"))


@bp.route("/bookings/<int:booking_id>/accept-date", methods=["POST"])
def booking_accept_alternative(booking_id):
    return _act(
        booking_id,
        service.accept_alternative,
        "New date accepted. The booking is confirmed.",
    )


@bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
def booking_cancel(booking_id):
    return _act(booking_id, service.cancel, "Request cancelled.")
