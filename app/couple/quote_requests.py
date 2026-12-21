
"""Couple quote requests, quotation acceptance, booking, and messaging."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..api.search import visible_vendor
from ..extensions import db
from ..models import Booking, QuoteMessage, QuoteRequest, VendorQuote
from ..services.bookings import BookingError, create_request
from ..services.notifications import create_notification
from ..utils import today_bd
from . import bp, current_project


@bp.route("/quote-requests/new/<int:vendor_id>", methods=["GET", "POST"])
def quote_request_new(vendor_id):
    project = current_project()
    vendor = visible_vendor(vendor_id)

    if vendor is None or vendor.category is None or not vendor.category.active:
        flash("This vendor is currently unavailable.", "warning")
        return redirect(url_for("main.vendors"))

    form_data = {
        "wedding_date": request.form.get(
            "wedding_date", project.wedding_date.isoformat()
        ),
        "guest_count": request.form.get(
            "guest_count", str(project.expected_guest_count)
        ),
        "requirements": request.form.get("requirements", ""),
    }

    if request.method == "POST":
        errors = []

        try:
            wedding_date = date.fromisoformat(form_data["wedding_date"])
            if wedding_date < today_bd():
                errors.append("The wedding date cannot be in the past.")
        except ValueError:
            wedding_date = None
            errors.append("Please enter a valid wedding date.")

        try:
            guest_count = int(form_data["guest_count"])
            if not 1 <= guest_count <= 5000:
                errors.append("Guest count must be between 1 and 5,000.")
        except (TypeError, ValueError):
            guest_count = None
            errors.append("Please enter a valid guest count.")

        requirements = form_data["requirements"].strip()

        if len(requirements) < 10:
            errors.append(
                "Please describe your requirements in at least 10 characters."
            )
        elif len(requirements) > 3000:
            errors.append("Requirements cannot exceed 3,000 characters.")

        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            quote_request = QuoteRequest(
                project_id=project.id,
                couple_id=current_user.id,
                vendor_id=vendor.id,
                vendor_name_snapshot=vendor.business_name,
                category_name_snapshot=vendor.category.name,
                wedding_date=wedding_date,
                guest_count=guest_count,
                requirements=requirements,
            )

            db.session.add(quote_request)
            db.session.flush()
            # Module 3, member 2: tell the vendor (in-app notification and email).
            from ..services.notification_events import new_quote_request
            new_quote_request(quote_request)
            db.session.commit()

            flash("Your quote request has been sent to the vendor.", "success")
            return redirect(
                url_for("couple.quote_request_new", vendor_id=vendor.id)
            )

    return render_template(
        "couple/quote_request_new.html",
        vendor=vendor,
        project=project,
        form_data=form_data,
        today=today_bd(),
    )


@bp.route("/quote-requests")
def quote_requests():
    project = current_project()

    requests_list = (
        QuoteRequest.query
        .filter_by(
            couple_id=current_user.id,
            project_id=project.id,
        )
        .order_by(QuoteRequest.created_at.desc(), QuoteRequest.id.desc())
        .all()
    )

    return render_template(
        "couple/quote_requests.html",
        requests_list=requests_list,
        project=project,
    )


@bp.route("/quote-requests/<int:request_id>", methods=["GET", "POST"])
def quote_request_detail(request_id):
    project = current_project()

    quote_request = QuoteRequest.query.filter_by(
        id=request_id,
        couple_id=current_user.id,
        project_id=project.id,
    ).first()

    if quote_request is None:
        abort(404)

    if request.method == "POST":
        action = request.form.get("action", "send_message")

        if action == "accept_quote":
            try:
                quote_id = int(request.form.get("quote_id", ""))
            except (TypeError, ValueError):
                abort(400)

            quote = VendorQuote.query.filter_by(
                id=quote_id,
                request_id=quote_request.id,
            ).first()

            if quote is None:
                abort(404)

            existing_booking = Booking.query.filter_by(
                request_id=quote_request.id
            ).first()

            if existing_booking:
                flash("A booking already exists for this request.", "info")
                return redirect(
                    url_for(
                        "couple.checkout",
                        booking_id=existing_booking.id,
                    )
                )

            if quote.status != "offered":
                flash("This quotation is no longer available to accept.", "warning")
                return redirect(
                    url_for(
                        "couple.quote_request_detail",
                        request_id=request_id,
                    )
                )

            if quote.valid_until and quote.valid_until < today_bd():
                flash("This quotation has expired.", "warning")
                return redirect(
                    url_for(
                        "couple.quote_request_detail",
                        request_id=request_id,
                    )
                )

            total = Decimal(str(quote.total))
            deposit = (total * Decimal("0.20")).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            )

            # Create the Member 4 booking request first.
            # The vendor must accept it before the couple can pay.
            try:
                booking_request = create_request(
                    project,
                    quote_request.vendor,
                    quote_request.wedding_date,
                    quote_request.guest_count,
                    quote_request.requirements,
                )
            except BookingError as exc:
                flash(exc.message, "warning")
                return redirect(
                    url_for(
                        "couple.quote_request_detail",
                        request_id=request_id,
                    )
                )

            booking = Booking(
                request_id=quote_request.id,
                booking_request_id=booking_request.id,
                quote_id=quote.id,
                project_id=quote_request.project_id,
                vendor_id=quote_request.vendor_id,
                category_id=quote_request.vendor.category_id,
                wedding_date=quote_request.wedding_date,
                agreed_amount=total,
                deposit_amount=deposit,
                status="awaiting_vendor",
            )

            quote.status = "accepted"
            quote_request.status = "booking_pending"

            db.session.add(booking)

            create_notification(
                user_id=quote_request.vendor.user_id,
                title="Quotation accepted ? booking review required",
                message=(
                    f"The couple accepted your quotation for "
                    f"{quote_request.category_name_snapshot}. "
                    f"Please review the booking request."
                ),
                link=url_for(
                    "vendor.quote_request_detail",
                    request_id=quote_request.id,
                ),
            )

            db.session.commit()

            flash(
                "Quotation accepted. Your booking is now waiting for vendor approval. "
                "You can pay the deposit after the vendor accepts.",
                "success",
            )

            return redirect(
                url_for("couple.checkout", booking_id=booking.id)
            )

        body = request.form.get("body", "").strip()

        if not body:
            flash("Please write a message first.", "danger")

        elif len(body) > 2000:
            flash("Messages cannot exceed 2,000 characters.", "danger")

        else:
            message = QuoteMessage(
                request_id=quote_request.id,
                sender_id=current_user.id,
                body=body,
            )

            db.session.add(message)

            create_notification(
                user_id=quote_request.vendor.user_id,
                title="New message from a couple",
                message=(
                    f"You received a new message about "
                    f"{quote_request.category_name_snapshot}."
                ),
                link=url_for(
                    "vendor.quote_request_detail",
                    request_id=quote_request.id,
                ),
            )

            db.session.commit()
            flash("Your message has been sent to the vendor.", "success")

        return redirect(
            url_for(
                "couple.quote_request_detail",
                request_id=request_id,
            )
        )

    quotes = sorted(
        quote_request.quotes,
        key=lambda quote: quote.revision,
        reverse=True,
    )

    messages = (
        QuoteMessage.query
        .filter_by(request_id=quote_request.id)
        .order_by(QuoteMessage.created_at.asc(), QuoteMessage.id.asc())
        .all()
    )

    return render_template(
        "couple/quote_request_detail.html",
        quote_request=quote_request,
        quotes=quotes,
        messages=messages,
    )


@bp.route("/checkout/<int:booking_id>")
def checkout(booking_id):
    project = current_project()

    booking = (
        Booking.query
        .join(QuoteRequest, Booking.request_id == QuoteRequest.id)
        .filter(
            Booking.id == booking_id,
            Booking.project_id == project.id,
            QuoteRequest.couple_id == current_user.id,
        )
        .first()
    )

    if booking is None:
        abort(404)

    return render_template(
        "couple/checkout.html",
        booking=booking,
    )
