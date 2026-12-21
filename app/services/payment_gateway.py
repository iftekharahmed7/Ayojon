"""Module 4: bKash payments, shared by vendor plan fees (Module 3, member 1) and booking deposits.

The bKash calls themselves are in app/api/bkash.py (tokenized checkout: create -> the customer pays
on bKash's page -> bKash sends them back to our callback with ?paymentID=...&status=... -> execute).

start()   creates the payment and returns where to send the customer
finish()  runs after the callback and asks bKash whether the money really arrived

Without bKash keys in .env, development uses a demo payment page instead (clearly marked "DEMO",
no money moves). In production the demo page is switched off.
"""
import logging
import os
import secrets
from decimal import Decimal

from flask import current_app, url_for

log = logging.getLogger("ayojon.payments")

BKASH = "bkash"
DEMO = "demo"
PROVIDER_LABELS = {BKASH: "bKash", DEMO: "Demo payment (no money moved)", "sslcommerz": "SSLCOMMERZ"}


def _bkash():
    """app/api/bkash.py, imported when first used (importing app.api at start-up would loop)."""
    from ..api import bkash
    return bkash


class GatewayError(Exception):
    """Something went wrong. `message` is safe to show."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def bkash_ready():
    return all(os.getenv(name) for name in ("BKASH_USERNAME", "BKASH_PASSWORD", "BKASH_APP_KEY", "BKASH_APP_SECRET"))


def demo_allowed():
    return bool(current_app.config.get("ALLOW_DEMO_PAYMENTS")) and not bkash_ready()


def provider_name():
    """Which provider start() will use right now, or None when payments are not possible."""
    if bkash_ready():
        return BKASH
    if demo_allowed():
        return DEMO
    return None


def start(amount, invoice_number, callback_url, payer_reference="Ayojon"):
    """Create a payment. Returns (provider, payment_id, url to send the customer to)."""
    amount = Decimal(amount).quantize(Decimal("0.01"))
    provider = provider_name()
    if provider == BKASH:
        bkash = _bkash()
        try:
            result = bkash.create_payment(amount, invoice_number, callback_url, payer_reference)
        except bkash.BkashError as exc:
            log.warning("bKash create failed for %s: %s", invoice_number, exc)
            raise GatewayError("bKash could not start the payment. Please try again in a minute.") from None
        return BKASH, result["paymentID"], result["bkashURL"]
    if provider == DEMO:
        payment_id = "DEMO-" + secrets.token_hex(8).upper()
        return DEMO, payment_id, url_for("payments_demo.page", payment_id=payment_id, amount=f"{amount:.2f}",
                                         invoice=invoice_number, back=callback_url)
    raise GatewayError("Online payment is not set up yet. Please contact Ayojon support.")


def finish(provider, payment_id, status, expected_amount):
    """After the callback. Returns (paid, transaction id or None, message for the user)."""
    if status == "cancel":
        return False, None, "The payment was cancelled."
    if status != "success":
        return False, None, "The payment did not go through."
    if provider == DEMO:
        if not current_app.config.get("ALLOW_DEMO_PAYMENTS"):
            return False, None, "Demo payments are switched off."
        return True, "DEMO-TRX-" + secrets.token_hex(5).upper(), "Demo payment completed (no money moved)."
    if provider != BKASH:
        return False, None, "Unknown payment provider."

    bkash = _bkash()
    try:
        result = bkash.execute_payment(payment_id)
    except bkash.BkashError as exc:
        # The payment may already be executed (for example a refreshed page). Ask bKash for its status.
        log.info("bKash execute for %s answered: %s. Checking the status.", payment_id, exc)
        try:
            result = bkash.query_payment(payment_id)
        except bkash.BkashError:
            log.warning("bKash status check failed for %s", payment_id)
            return False, None, "We could not confirm the payment with bKash. If money was taken, contact support."

    completed = str(result.get("transactionStatus", "")).lower() == "completed"
    try:
        amount_ok = Decimal(str(result.get("amount", "0"))).quantize(Decimal("0.01")) == \
            Decimal(expected_amount).quantize(Decimal("0.01"))
    except (ArithmeticError, ValueError):
        amount_ok = False
    trx_id = result.get("trxID")
    if completed and amount_ok and trx_id:
        return True, str(trx_id), "Payment received through bKash."
    log.warning("bKash payment %s not accepted: status=%s amount_ok=%s", payment_id,
                result.get("transactionStatus"), amount_ok)
    return False, None, "bKash did not confirm the payment."


def new_invoice_number(prefix):
    """For example 'PLAN-7F3A2C91D0'. Short enough for bKash (max 50 characters)."""
    return f"{prefix}-{secrets.token_hex(5).upper()}"
