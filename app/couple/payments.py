"""Couple payment routes and bKash callback verification."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from flask import current_app, redirect, request, url_for, flash
from flask_login import current_user

from ..extensions import db, csrf
from ..models import Booking, PaymentTransaction
from ..api.bkash import BkashError, create_payment, execute_payment
from . import bp, current_project


@bp.post("/checkout/<int:booking_id>/pay")
def start_bkash_payment(booking_id):
    """Start a bKash payment for the booking deposit."""

    project = current_project()

    booking = Booking.query.filter_by(
        id=booking_id,
        project_id=project.id,
    ).first_or_404()

    if booking.status == "confirmed":
        flash("This booking is already confirmed.", "info")
        return redirect(url_for("couple.checkout", booking_id=booking.id))

    if booking.status != "pending_deposit":
        flash("This booking is not awaiting a deposit.", "warning")
        return redirect(url_for("couple.checkout", booking_id=booking.id))

    linked_request = booking.booking_request
    if linked_request is None or linked_request.status != "accepted":
        flash(
            "Vendor approval is required before paying the deposit.",
            "warning",
        )
        return redirect(url_for("couple.checkout", booking_id=booking.id))

    amount = Decimal(str(booking.deposit_amount)).quantize(
        Decimal("0.01")
    )

    if amount <= 0:
        flash("The deposit amount is invalid.", "danger")
        return redirect(url_for("couple.checkout", booking_id=booking.id))

    existing_payment = PaymentTransaction.query.filter_by(
        booking_id=booking.id,
        provider="bkash",
        status="pending",
    ).first()

    if existing_payment:
        flash(
            "A bKash payment is already pending for this booking. "
            "Please wait for its result before trying again.",
            "warning",
        )
        return redirect(url_for("couple.checkout", booking_id=booking.id))

    reference = f"AYJ-{booking.id}-{uuid4().hex[:12]}"

    transaction = PaymentTransaction(
        booking_id=booking.id,
        provider="bkash",
        merchant_reference=reference,
        amount=amount,
        currency="BDT",
        status="pending",
        idempotency_key=uuid4().hex,
    )

    db.session.add(transaction)
    db.session.commit()

    try:
        callback_url = url_for(
            "couple.bkash_callback",
            reference=reference,
            _external=True,
        )

        result = create_payment(
            amount=amount,
            invoice_number=reference,
            callback_url=callback_url,
            payer_reference=f"Booking {booking.id}",
        )

    except BkashError as exc:
        transaction.status = "failed"
        db.session.commit()
        current_app.logger.warning("bKash payment creation failed: %s", exc)
        flash(str(exc), "danger")
        return redirect(url_for("couple.checkout", booking_id=booking.id))

    except Exception:
        transaction.status = "failed"
        db.session.commit()
        current_app.logger.exception("Unexpected bKash payment error.")
        flash("Could not start the payment. Please try again.", "danger")
        return redirect(url_for("couple.checkout", booking_id=booking.id))

    return redirect(result["bkashURL"])


@bp.route("/payments/bkash/callback", methods=["GET", "POST"])
@csrf.exempt
def bkash_callback():
    """Verify the payment directly with bKash before updating our database."""

    reference = request.values.get("reference", "").strip()
    payment_id = request.values.get("paymentID", "").strip()
    gateway_status = request.values.get("status", "").strip().lower()

    if not reference:
        return "Missing payment reference.", 400

    transaction = PaymentTransaction.query.filter_by(
        merchant_reference=reference,
        provider="bkash",
    ).first()

    if transaction is None:
        return "Payment record not found.", 404

    # Repeated callbacks must never process a successful payment twice.
    if transaction.status == "success":
        return redirect(
            url_for(
                "couple.checkout",
                booking_id=transaction.booking_id,
            )
        )

    if transaction.status != "pending":
        return "This payment is no longer pending.", 400

    if gateway_status != "success" or not payment_id:
        return "Payment was not completed. You can return to Ayyojon.", 200

    booking = db.session.get(Booking, transaction.booking_id)

    if booking is None:
        return "Booking record not found.", 404

    linked_request = booking.booking_request
    if linked_request is None or linked_request.status != "accepted":
        current_app.logger.warning(
            "Rejected bKash callback for booking %s without vendor approval.",
            booking.id,
        )
        return "Vendor approval is required before deposit payment.", 409

    try:
        result = execute_payment(payment_id)

        expected_amount = Decimal(str(transaction.amount)).quantize(
            Decimal("0.01")
        )
        returned_amount = Decimal(str(result.get("amount", "0"))).quantize(
            Decimal("0.01")
        )

        verified = (
            str(result.get("transactionStatus", "")).lower() == "completed"
            and returned_amount == expected_amount
            and result.get("currency") == "BDT"
            and result.get("merchantInvoiceNumber") == reference
            and bool(result.get("trxID"))
        )

        if not verified:
            current_app.logger.warning(
                "bKash verification did not match transaction %s.",
                reference,
            )
            transaction.status = "failed"
            db.session.commit()
            return "Payment could not be verified. Please contact support.", 400

        transaction.provider_transaction_id = str(result["trxID"])
        transaction.status = "success"
        transaction.verified_at = datetime.utcnow()

        booking.status = "confirmed"
        booking.confirmed_at = datetime.utcnow()

        db.session.commit()

        return redirect(
            url_for(
                "couple.checkout",
                booking_id=booking.id,
            )
        )

    except (BkashError, InvalidOperation):
        db.session.rollback()
        current_app.logger.exception(
            "Could not verify bKash payment %s.",
            reference,
        )
        return "Payment verification is temporarily unavailable. Please contact support.", 502

    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Unexpected error while processing bKash callback."
        )
        return "Payment verification failed unexpectedly.", 500



