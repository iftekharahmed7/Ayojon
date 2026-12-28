"""Booking deposit add-on: pay button, payment callback, and the once-a-minute release check.

POST /couple/booking-deposits/<request id>/pay      start the payment (bKash, or the demo page)
GET  /couple/booking-deposits/callback              the payment page sends the couple back here
The callback only trusts the gateway's answer and the amount saved in the database, never the browser.
"""
import logging
import time
from decimal import Decimal

from flask import flash, redirect, request, url_for

from ..booking_deposit_models import UNPAID, BookingDeposit
from ..extensions import db
from ..services import booking_deposit as service
from ..services import payment_gateway as gateway
from . import PAYMENT_CALLBACKS, bp, current_project

log = logging.getLogger("ayojon.booking_deposit")
PAYMENT_CALLBACKS.add("couple.booking_deposit_callback")      # the gateway's redirect has no login cookie check
service.register()                                              # listen for accepted bookings

CHECK_EVERY = 60
_last_check = [0.0]


def _back():
    return redirect(url_for("couple.bookings"))


@bp.post("/booking-deposits/<int:request_id>/pay")
def booking_deposit_pay(request_id):
    project = current_project()
    deposit = service.deposit_of(request_id)
    if deposit is None or deposit.booking_request.project_id != project.id:
        flash("We could not find that booking.", "warning")
        return _back()
    if not service.can_pay(deposit):
        flash("This deposit can no longer be paid. The date may have been released.", "warning")
        return _back()
    amount = Decimal(deposit.amount).quantize(Decimal("0.01"))
    reference = gateway.new_invoice_number(f"DEP-{deposit.id}")
    try:
        provider, payment_id, url = gateway.start(
            amount, reference, url_for("couple.booking_deposit_callback", _external=True),
            payer_reference=project.owner.phone)
    except gateway.GatewayError as exc:
        flash(exc.message, "danger")
        return _back()
    deposit.provider, deposit.payment_id, deposit.merchant_reference = provider, payment_id, reference
    db.session.commit()
    return redirect(url)


@bp.get("/booking-deposits/callback")
def booking_deposit_callback():
    deposit = db.session.execute(db.select(BookingDeposit).where(
        BookingDeposit.payment_id == request.args.get("paymentID", ""))).scalar_one_or_none()
    if deposit is None:
        flash("We could not find that payment.", "danger")
        return redirect(url_for("couple.bookings"))
    if deposit.state == "paid":
        flash("This deposit was already received.", "info")
        return _back()
    if deposit.state != UNPAID or deposit.booking_request.status != "accepted":
        flash("This payment is closed because the date was released. Please send a new booking request.", "warning")
        return _back()
    paid, trx_id, message = gateway.finish(deposit.provider, deposit.payment_id,
                                           request.args.get("status", ""), deposit.amount)
    if not paid:
        flash(message, "warning")
        return _back()
    service.mark_paid(deposit, trx_id)          # paid even if the 24 hours ended while the couple was paying
    flash(f"{message} Your booking is confirmed.", "success")
    return _back()


@bp.before_app_request
def _release_unpaid_dates():
    now = time.monotonic()
    if now - _last_check[0] < CHECK_EVERY:
        return
    _last_check[0] = now
    try:
        service.sweep()
    except Exception:
        db.session.rollback()
        log.exception("Booking deposit check failed")


@bp.app_context_processor
def _booking_deposit_for_templates():
    return {"booking_deposit": service.info}
