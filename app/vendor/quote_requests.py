"""Vendor incoming quote requests, quotations, and messaging."""

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..models import Booking, QuoteMessage, QuoteRequest, VendorQuote, QuotationItem
from ..services import bookings as booking_service
from ..services import payment_hold as payment_hold_service
from ..services.bookings import BookingError
from ..services.notifications import create_notification
from ..utils import today_bd
from . import bp


CENT = Decimal("0.01")


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@bp.route("/quote-requests")
def quote_requests():
    vendor_id = current_user.vendor_profile.id

    requests_list = (
        QuoteRequest.query
        .filter_by(vendor_id=vendor_id)
        .order_by(QuoteRequest.created_at.desc(), QuoteRequest.id.desc())
        .all()
    )

    return render_template(
        "vendor/quote_requests.html",
        requests_list=requests_list,
    )


@bp.route("/quote-requests/<int:request_id>", methods=["GET", "POST"])
def quote_request_detail(request_id):
    vendor_id = current_user.vendor_profile.id

    quote_request = QuoteRequest.query.filter_by(
        id=request_id,
        vendor_id=vendor_id,
    ).first()

    if quote_request is None:
        abort(404)

    if request.method == "POST":

        # VENDOR MESSAGE REPLY
        action = request.form.get("action", "send_quote")

        if action == "send_message":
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
                    user_id=quote_request.couple_id,
                    title="New message from a vendor",
                    message=f"You received a new message about {quote_request.category_name_snapshot}.",
                    link=url_for(
                        "couple.quote_request_detail",
                        request_id=quote_request.id,
                    ),
                )

                db.session.commit()

                flash("Your message has been sent to the couple.", "success")

            return redirect(
                url_for(
                    "vendor.quote_request_detail",
                    request_id=request_id,
                )
            )

        # VENDOR FINAL BOOKING DECISION
        if action in ("final_approve", "final_reject"):
            booking = Booking.query.filter_by(
                request_id=quote_request.id
            ).first()

            if (
                booking is None
                or booking.status != "awaiting_vendor"
                or quote_request.status != "booking_pending"
                or booking.quote is None
                or booking.quote.status != "accepted"
            ):
                flash(
                    "There is no pending final booking decision for this request.",
                    "warning",
                )
                return redirect(
                    url_for("vendor.quote_request_detail", request_id=request_id)
                )

            availability = booking.booking_request

            if (
                availability is None
                or availability.project_id != quote_request.project_id
                or availability.vendor_id != vendor_id
                or availability.service_date != booking.wedding_date
                or availability.status != "accepted"
            ):
                flash(
                    "The linked availability approval is invalid. "
                    "Please review the booking before proceeding.",
                    "danger",
                )
                return redirect(
                    url_for("vendor.quote_request_detail", request_id=request_id)
                )

            if action == "final_approve":
                booking.status = "pending_deposit"
                quote_request.status = "booking_approved"

                create_notification(
                    user_id=quote_request.couple_id,
                    title="Your booking has been approved",
                    message=(
                        f"{quote_request.vendor_name_snapshot} gave final approval "
                        "to your booking. You can now pay the deposit."
                    ),
                    link=url_for(
                        "couple.checkout",
                        booking_id=booking.id,
                    ),
                )

                db.session.commit()
                payment_hold_service.start_missing_holds()
                flash(
                    "Final approval completed. The couple has 24 hours to pay the deposit.",
                    "success",
                )

            else:
                try:
                    booking_service.cancel(availability, "vendor")
                except BookingError as exc:
                    db.session.rollback()
                    flash(str(exc), "danger")
                    return redirect(
                        url_for(
                            "vendor.quote_request_detail",
                            request_id=request_id,
                        )
                    )

                # The availability cancellation listener marks the financial
                # booking cancelled. Keep the final vendor decision explicit.
                booking.status = "declined"
                quote_request.status = "booking_declined"

                create_notification(
                    user_id=quote_request.couple_id,
                    title="Your booking was declined",
                    message=(
                        f"{quote_request.vendor_name_snapshot} declined the "
                        "booking after reviewing your accepted quotation. "
                        "The reserved date has been released."
                    ),
                    link=url_for(
                        "couple.quote_request_detail",
                        request_id=quote_request.id,
                    ),
                )

                db.session.commit()
                flash(
                    "Booking declined. The reserved availability date has been released.",
                    "success",
                )

            return redirect(
                url_for("vendor.quote_request_detail", request_id=request_id)
            )

        if action != "send_quote":
            abort(400)

        # Do not create another quotation after a financial booking exists.
        if Booking.query.filter_by(request_id=quote_request.id).first() is not None:
            flash(
                "A booking already exists for this quote request. "
                "A new quotation cannot be submitted.",
                "warning",
            )
            return redirect(
                url_for("vendor.quote_request_detail", request_id=request_id)
            )

        # VENDOR QUOTATION SUBMISSION
        descriptions = request.form.getlist("item_description")
        quantities = request.form.getlist("item_quantity")
        prices = request.form.getlist("item_unit_price")

        notes = request.form.get("notes", "").strip()
        discount_text = request.form.get("discount", "0").strip()
        expiry_text = request.form.get("valid_until", "").strip()

        errors = []
        items = []
        subtotal = Decimal("0.00")

        if not (len(descriptions) == len(quantities) == len(prices)):
            errors.append("Invalid quotation item data.")

        elif not 1 <= len(descriptions) <= 20:
            errors.append("Add between 1 and 20 quotation items.")

        else:
            for description, quantity_text, price_text in zip(
                descriptions, quantities, prices
            ):
                description = description.strip()

                if not description or len(description) > 200:
                    errors.append(
                        "Each item needs a description of 1-200 characters."
                    )
                    break

                try:
                    quantity = Decimal(quantity_text)
                    unit_price = Decimal(price_text)

                    if (
                        not quantity.is_finite()
                        or not unit_price.is_finite()
                        or quantity <= 0
                        or quantity > Decimal("100000")
                        or unit_price < 0
                        or unit_price > Decimal("9999999999")
                    ):
                        raise InvalidOperation

                    quantity = quantity.quantize(CENT)
                    unit_price = money(unit_price)
                    line_total = money(quantity * unit_price)

                    items.append({
                        "description": description,
                        "quantity": quantity,
                        "unit_price": unit_price,
                        "line_total": line_total,
                    })

                    subtotal += line_total

                except (InvalidOperation, ValueError):
                    errors.append(
                        "Enter a valid positive quantity and unit price for every item."
                    )
                    break

        try:
            discount = money(Decimal(discount_text))
            if not discount.is_finite() or discount < 0:
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            discount = Decimal("0.00")
            errors.append("Enter a valid discount amount.")

        subtotal = money(subtotal)

        if discount > subtotal:
            errors.append("Discount cannot exceed the subtotal.")

        if len(notes) > 2000:
            errors.append("Notes cannot exceed 2,000 characters.")

        valid_until = None

        if expiry_text:
            try:
                valid_until = date.fromisoformat(expiry_text)

                if valid_until < today_bd():
                    errors.append("Quotation expiry cannot be in the past.")

            except ValueError:
                errors.append("Enter a valid quotation expiry date.")

        if errors:
            for error in errors:
                flash(error, "danger")

            return redirect(
                url_for("vendor.quote_request_detail", request_id=request_id)
            )

        total = money(subtotal - discount)

        latest_revision = max(
            (quote.revision for quote in quote_request.quotes),
            default=0,
        )

        vendor_quote = VendorQuote(
            request_id=quote_request.id,
            revision=latest_revision + 1,
            subtotal=subtotal,
            discount=discount,
            total=total,
            notes=notes,
            valid_until=valid_until,
            status="offered",
        )

        for item in items:
            vendor_quote.items.append(
                QuotationItem(
                    description=item["description"],
                    quantity=item["quantity"],
                    unit_price=item["unit_price"],
                    line_total=item["line_total"],
                )
            )

        quote_request.status = "quoted"

        db.session.add(vendor_quote)

        create_notification(
            user_id=quote_request.couple_id,
            title="New quotation received",
            message=f"{quote_request.vendor_name_snapshot} sent you a quotation for {quote_request.category_name_snapshot}.",
            link=url_for(
                "couple.quote_request_detail",
                request_id=quote_request.id,
            ),
        )

        db.session.commit()

        flash("Your quotation has been sent to the couple.", "success")

        return redirect(
            url_for("vendor.quote_request_detail", request_id=request_id)
        )

    quotes = (
        VendorQuote.query
        .filter_by(request_id=quote_request.id)
        .order_by(VendorQuote.revision.desc())
        .all()
    )

    messages = (
        QuoteMessage.query
        .filter_by(request_id=quote_request.id)
        .order_by(QuoteMessage.created_at.asc(), QuoteMessage.id.asc())
        .all()
    )

    booking = Booking.query.filter_by(
        request_id=quote_request.id
    ).first()

    return render_template(
        "vendor/quote_request_detail.html",
        quote_request=quote_request,
        booking=booking,
        quotes=quotes,
        messages=messages,
        today=today_bd(),
    )
