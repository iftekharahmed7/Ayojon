"""Module 4: pay the booking deposit with bKash (next to SSLCOMMERZ from Module 3, member 3).

POST /couple/checkout/<id>/bkash     start the payment and send the couple to bKash
GET  /couple/payments/bkash/callback bKash sends the couple back (?paymentID=...&status=...)

The callback does not trust the browser: it asks bKash (execute / status) whether the money arrived
and checks the amount before the booking is confirmed. app/couple/__init__.py lets this callback
through without the couple check, so it only uses the paymentID, never the logged-in user.
"""
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from flask import current_app, flash, redirect, request, url_for

from ..extensions import db
from ..models import Booking, PaymentTransaction, utcnow
from ..services import payment_gateway as gateway
from ..services.notification_events import deposit_paid
from . import bp, current_project

PROVIDERS = (gateway.BKASH, gateway.DEMO)
WAIT_FOR_PENDING = timedelta(minutes=10)    # a newer attempt is blocked while one this young is open


def _checkout(booking_id):
    return redirect(url_for("couple.checkout", booking_id=booking_id))


@bp.post("/checkout/<int:booking_id>/bkash")
def start_bkash_payment(booking_id):
    booking = Booking.query.filter_by(id=booking_id, project_id=current_project().id).first_or_404()
    if booking.status != "pending_deposit":
        flash("This booking is not waiting for a deposit.", "warning")
        return _checkout(booking.id)

    open_rows = PaymentTransaction.query.filter(PaymentTransaction.booking_id == booking.id,
                                                PaymentTransaction.provider.in_(PROVIDERS),
                                                PaymentTransaction.status == "pending").all()
    for row in open_rows:
        if row.created_at > utcnow() - WAIT_FOR_PENDING:
            flash("A bKash payment for this booking was started a few minutes ago. Finish it, or wait "
                  "10 minutes and try again.", "warning")
            return _checkout(booking.id)
        row.status = "failed"                          # given up

    amount = Decimal(booking.deposit_amount).quantize(Decimal("0.01"))
    reference = gateway.new_invoice_number(f"AYJ-{booking.id}")
    try:
        provider, payment_id, url = gateway.start(
            amount, reference, url_for("couple.bkash_callback", _external=True),
            payer_reference=current_project().owner.phone)
    except gateway.GatewayError as exc:
        db.session.commit()
        flash(exc.message, "danger")
        return _checkout(booking.id)

    db.session.add(PaymentTransaction(
        booking_id=booking.id, provider=provider, merchant_reference=reference, provider_payment_id=payment_id,
        amount=amount, currency="BDT", status="pending", idempotency_key=uuid4().hex))
    db.session.commit()
    return redirect(url)


@bp.get("/payments/bkash/callback")
def bkash_callback():
    """bKash (or the demo page) sends the couple back here."""
    transaction = PaymentTransaction.query.filter(
        PaymentTransaction.provider_payment_id == request.args.get("paymentID", ""),
        PaymentTransaction.provider.in_(PROVIDERS)).first()
    if transaction is None:
        flash("We could not find that payment.", "danger")
        return redirect(url_for("couple.bookings"))
    booking = transaction.booking
    if transaction.status == "success":
        flash("This deposit was already received.", "info")
        return _checkout(booking.id)
    if transaction.status != "pending" or booking.status != "pending_deposit":
        flash("This payment is closed. Please start a new one from the booking.", "warning")
        return _checkout(booking.id)

    paid, trx_id, message = gateway.finish(transaction.provider, transaction.provider_payment_id,
                                           request.args.get("status", ""), transaction.amount)
    if not paid:
        transaction.status = "failed"
        db.session.commit()
        flash(message, "warning")
        return _checkout(booking.id)

    now = utcnow()
    transaction.status, transaction.provider_transaction_id, transaction.verified_at = "success", trx_id, now
    booking.status, booking.confirmed_at = "confirmed", now
    deposit_paid(transaction)                          # receipt email + notifications (Module 3)
    db.session.commit()
    current_app.logger.info("bKash deposit verified for booking %s.", booking.id)
    flash(f"{message} Your booking is confirmed. A receipt was emailed to you.", "success")
    return _checkout(booking.id)
