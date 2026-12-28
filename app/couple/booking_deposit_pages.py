"""Booking deposit add-on: pay button, payment callback, and the once-a-minute release check.

POST /couple/booking-deposits/<request id>/pay      start the payment (bKash, or the demo page)
GET  /couple/booking-deposits/callback              the payment page sends the couple back here
The callback only trusts the gateway's answer and the amount saved in the database, never the browser.
"""
import logging
import time
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from flask import flash, redirect, request, url_for
from flask_login import current_user

from ..api.shurjopay import ShurjoPayError
from ..api.shurjopay import create_payment as shurjopay_create_payment
from ..api.shurjopay import verify_payment as shurjopay_verify_payment
from ..booking_deposit_models import UNPAID, BookingDeposit
from ..extensions import db
from ..services import booking_deposit as service
from ..services import payment_gateway as gateway
from . import PAYMENT_CALLBACKS, bp, current_project

log = logging.getLogger("ayojon.booking_deposit")
PAYMENT_CALLBACKS.add("couple.booking_deposit_callback")      # the gateway's redirect has no login cookie check
PAYMENT_CALLBACKS.update({"couple.booking_deposit_shurjopay_return", "couple.booking_deposit_shurjopay_cancel"})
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


# ----- ShurjoPay (same code path as member 3's checkout page, but for a booking deposit) ---------------
@bp.post("/booking-deposits/<int:request_id>/pay/shurjopay")
def booking_deposit_pay_shurjopay(request_id):
    project = current_project()
    deposit = service.deposit_of(request_id)
    if deposit is None or deposit.booking_request.project_id != project.id:
        flash("We could not find that booking.", "warning")
        return _back()
    if not service.can_pay(deposit):
        flash("This deposit can no longer be paid. The date may have been released.", "warning")
        return _back()
    amount = Decimal(deposit.amount).quantize(Decimal("0.01"))
    reference = f"DEP-{deposit.id}-{uuid4().hex[:12]}"
    try:
        result = shurjopay_create_payment(
            amount=amount, order_id=reference,
            return_url=url_for("couple.booking_deposit_shurjopay_return", _external=True),
            cancel_url=url_for("couple.booking_deposit_shurjopay_cancel", _external=True),
            customer_name=current_user.name or "Ayojon Customer",
            customer_phone=current_user.phone or "01700000000",
            customer_email=current_user.email, client_ip=request.remote_addr or "127.0.0.1")
        if (str(result.get("customer_order_id")) != reference
                or Decimal(str(result.get("amount"))) != amount
                or str(result.get("currency", "")).upper() != "BDT"):
            raise ShurjoPayError("ShurjoPay returned mismatched checkout details.")
    except (ShurjoPayError, InvalidOperation, TypeError, ValueError) as exc:
        log.warning("ShurjoPay start failed for deposit %s: %s", deposit.id, exc)
        flash(f"Could not start ShurjoPay payment: {exc}", "danger")
        return _back()
    deposit.provider, deposit.payment_id, deposit.merchant_reference = "shurjopay", str(result["sp_order_id"]), reference
    db.session.commit()
    return redirect(result["checkout_url"])


def _shurjopay_callback():
    order_id = (request.args.get("order_id") or "").strip()
    deposit = None
    if order_id:
        deposit = db.session.execute(db.select(BookingDeposit).where(
            BookingDeposit.provider == "shurjopay", BookingDeposit.payment_id == order_id)).scalar_one_or_none()
    if deposit is None:
        flash("We could not find that payment.", "danger")
        return redirect(url_for("couple.bookings"))
    if deposit.state == "paid":
        flash("This deposit was already received.", "info")
        return _back()
    if deposit.state != UNPAID or deposit.booking_request.status != "accepted":
        flash("This payment is closed because the date was released. Please send a new booking request.", "warning")
        return _back()
    try:
        result = shurjopay_verify_payment(order_id)
        valid = (str(result.get("sp_code")) == "1000"
                 and str(result.get("order_id")) == order_id
                 and str(result.get("customer_order_id")) == deposit.merchant_reference
                 and str(result.get("currency", "")).upper() == "BDT"
                 and Decimal(str(result.get("amount"))) == Decimal(str(deposit.amount))
                 and Decimal(str(result.get("discount_amount", "0") or "0")) == Decimal("0"))
    except (ShurjoPayError, InvalidOperation, TypeError, ValueError):
        db.session.rollback()
        log.exception("ShurjoPay verification failed for deposit %s", deposit.id)
        flash("Payment verification could not be completed. Your booking has not been confirmed.", "warning")
        return _back()
    if not valid:
        flash("ShurjoPay could not verify this payment as successful.", "warning")
        return _back()
    bank_trx = str(result.get("bank_trx_id") or "").strip()
    service.mark_paid(deposit, bank_trx if bank_trx not in ("", "0") else order_id)
    flash("ShurjoPay deposit verified. Your booking is confirmed!", "success")
    return _back()


@bp.get("/payments/shurjopay/deposit-return")
def booking_deposit_shurjopay_return():
    return _shurjopay_callback()


@bp.get("/payments/shurjopay/deposit-cancel")
def booking_deposit_shurjopay_cancel():
    return _shurjopay_callback()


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
