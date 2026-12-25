"""Couple payment routes and SSLCOMMERZ callback verification."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from flask import current_app, redirect, request, url_for, flash
from flask_login import current_user

from ..extensions import db, csrf
from ..models import Booking, PaymentTransaction
from ..api.sslcommerz import SSLCOMMERZError, create_payment, validate_payment
from . import bp, current_project
from ..api.shurjopay import (
    ShurjoPayError,
    create_payment as shurjopay_create_payment,
    verify_payment as shurjopay_verify_payment,
)


def _checkout_redirect(booking_id):
    return redirect(
        url_for("couple.checkout", booking_id=booking_id)
    )


def _find_transaction():
    reference = (
        request.values.get("tran_id")
        or request.values.get("merchant_reference")
        or ""
    ).strip()

    if not reference:
        return None

    return PaymentTransaction.query.filter_by(
        merchant_reference=reference,
        provider="sslcommerz",
    ).first()


def _verify_successful_payment():
    """Verify a callback with SSLCOMMERZ before confirming the booking."""

    transaction = _find_transaction()

    if transaction is None:
        return "Payment record not found.", 404

    if transaction.status == "success":
        return "Payment already verified.", 200

    if transaction.status != "pending":
        return "This payment is no longer pending.", 400

    booking = db.session.get(Booking, transaction.booking_id)

    if booking is None:
        return "Booking record not found.", 404

    if booking.status != "pending_deposit":
        current_app.logger.warning(
            "Rejected SSLCOMMERZ callback for booking %s with status %s.",
            booking.id,
            booking.status,
        )
        return "Booking is not awaiting deposit payment.", 409

    val_id = request.values.get("val_id", "").strip()

    if not val_id:
        return "Missing SSLCOMMERZ validation ID.", 400

    try:
        # Never trust the browser callback alone.
        result = validate_payment(val_id)

        gateway_status = str(
            result.get("status", "")
        ).strip().upper()

        if gateway_status not in {"VALID", "VALIDATED"}:
            current_app.logger.warning(
                "SSLCOMMERZ validation rejected transaction %s: %s",
                transaction.merchant_reference,
                gateway_status,
            )
            return "SSLCOMMERZ could not verify this payment.", 400

        returned_reference = str(
            result.get("tran_id", "")
        ).strip()

        returned_amount = Decimal(
            str(result.get("amount", "0"))
        ).quantize(Decimal("0.01"))

        expected_amount = Decimal(
            str(transaction.amount)
        ).quantize(Decimal("0.01"))

        returned_currency = str(
            result.get("currency", "")
        ).strip().upper()

        verified = (
            returned_reference == transaction.merchant_reference
            and returned_amount == expected_amount
            and returned_currency == transaction.currency.upper()
            and transaction.currency.upper() == "BDT"
        )

        if not verified:
            current_app.logger.warning(
                "SSLCOMMERZ verification mismatch for transaction %s.",
                transaction.merchant_reference,
            )
            return "Payment details did not match. Please contact support.", 400

        # Risk level 1 requires manual review.
        if str(result.get("risk_level", "0")).strip() == "1":
            current_app.logger.warning(
                "SSLCOMMERZ marked transaction %s for risk review.",
                transaction.merchant_reference,
            )
            return (
                "Payment received but requires additional review. "
                "The booking has not yet been confirmed.",
                202,
            )

        provider_transaction_id = str(
            result.get("bank_tran_id")
            or result.get("val_id")
            or val_id
        ).strip()

        if not provider_transaction_id:
            return "Missing provider transaction ID.", 400

        now = datetime.utcnow()

        transaction.provider_transaction_id = provider_transaction_id
        transaction.status = "success"
        transaction.verified_at = now

        booking.status = "confirmed"
        booking.confirmed_at = now

        # Module 3, member 2: payment receipt for the couple, note for the vendor.
        from ..services.notification_events import deposit_paid
        deposit_paid(transaction)

        db.session.commit()

        current_app.logger.info(
            "SSLCOMMERZ payment verified for booking %s.",
            booking.id,
        )

        return _checkout_redirect(booking.id)

    except (SSLCOMMERZError, InvalidOperation, TypeError, ValueError):
        db.session.rollback()
        current_app.logger.exception(
            "Could not verify SSLCOMMERZ payment."
        )
        return (
            "Payment verification is temporarily unavailable. "
            "Please check again later.",
            502,
        )

    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Unexpected SSLCOMMERZ callback error."
        )
        return "Payment verification failed unexpectedly.", 500


@bp.post("/checkout/<int:booking_id>/pay")
def start_sslcommerz_payment(booking_id):
    """Start an SSLCOMMERZ hosted checkout for the booking deposit."""

    project = current_project()

    booking = Booking.query.filter_by(
        id=booking_id,
        project_id=project.id,
    ).first_or_404()

    if booking.status == "confirmed":
        flash("This booking is already confirmed.", "info")
        return _checkout_redirect(booking.id)

    if booking.status != "pending_deposit":
        flash("This booking is not awaiting a deposit.", "warning")
        return _checkout_redirect(booking.id)

    try:
        amount = Decimal(
            str(booking.deposit_amount)
        ).quantize(Decimal("0.01"))

        if not amount.is_finite() or amount < Decimal("10.00"):
            flash(
                "The deposit must be at least BDT 10.00 for SSLCOMMERZ.",
                "danger",
            )
            return _checkout_redirect(booking.id)

        if amount > Decimal("500000.00"):
            flash("The deposit exceeds the SSLCOMMERZ limit.", "danger")
            return _checkout_redirect(booking.id)

    except (InvalidOperation, TypeError, ValueError):
        flash("The deposit amount is invalid.", "danger")
        return _checkout_redirect(booking.id)

    existing_payment = PaymentTransaction.query.filter_by(
        booking_id=booking.id,
        provider="sslcommerz",
        status="pending",
    ).first()

    if existing_payment:
        flash(
            "An SSLCOMMERZ payment is already pending for this booking. "
            "Please wait for its result before trying again.",
            "warning",
        )
        return _checkout_redirect(booking.id)

    reference = f"AYJ-{booking.id}-{uuid4().hex[:12]}"

    transaction = PaymentTransaction(
        booking_id=booking.id,
        provider="sslcommerz",
        merchant_reference=reference,
        amount=amount,
        currency="BDT",
        status="pending",
        idempotency_key=uuid4().hex,
    )

    db.session.add(transaction)
    db.session.commit()

    try:
        success_url = url_for(
            "couple.sslcommerz_success",
            _external=True,
        )

        fail_url = url_for(
            "couple.sslcommerz_fail",
            _external=True,
        )

        cancel_url = url_for(
            "couple.sslcommerz_cancel",
            _external=True,
        )

        ipn_url = url_for(
            "couple.sslcommerz_ipn",
            _external=True,
        )

        result = create_payment(
            amount=amount,
            tran_id=reference,
            success_url=success_url,
            fail_url=fail_url,
            cancel_url=cancel_url,
            ipn_url=ipn_url,
            customer_name=current_user.name,
            customer_phone=current_user.phone,
            customer_email=current_user.email,
        )

        return redirect(result["GatewayPageURL"])

    except SSLCOMMERZError as exc:
        # Keep the transaction pending because a timeout may occur
        # after the gateway has already received the initiation request.
        current_app.logger.warning(
            "SSLCOMMERZ initiation issue for %s: %s",
            reference,
            exc,
        )
        flash(
            "SSLCOMMERZ could not confirm the checkout request. "
            "The transaction is kept pending to prevent duplicate payments.",
            "warning",
        )
        return _checkout_redirect(booking.id)

    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Unexpected SSLCOMMERZ initiation error."
        )
        flash(
            "Could not start the payment. Please try again later.",
            "danger",
        )
        return _checkout_redirect(booking.id)


@bp.route(
    "/payments/sslcommerz/success",
    methods=["GET", "POST"],
)
@csrf.exempt
def sslcommerz_success():
    """Verify the successful payment with SSLCOMMERZ."""

    result = _verify_successful_payment()

    if request.values.get("tran_id"):
        transaction = _find_transaction()
        if transaction and transaction.status == "success":
            flash("Deposit payment verified successfully.", "success")
            return _checkout_redirect(transaction.booking_id)

    return result


@bp.route(
    "/payments/sslcommerz/fail",
    methods=["GET", "POST"],
)
@csrf.exempt
def sslcommerz_fail():
    """Record a failed gateway attempt."""

    transaction = _find_transaction()

    if transaction is None:
        return "Payment record not found.", 404

    if transaction.status == "pending":
        transaction.status = "failed"
        db.session.commit()

    flash("The SSLCOMMERZ payment was not completed.", "warning")
    return _checkout_redirect(transaction.booking_id)


@bp.route(
    "/payments/sslcommerz/cancel",
    methods=["GET", "POST"],
)
@csrf.exempt
def sslcommerz_cancel():
    """Record a cancelled gateway attempt."""

    transaction = _find_transaction()

    if transaction is None:
        return "Payment record not found.", 404

    if transaction.status == "pending":
        transaction.status = "failed"
        db.session.commit()

    flash("The payment was cancelled.", "info")
    return _checkout_redirect(transaction.booking_id)


@bp.route(
    "/payments/sslcommerz/ipn",
    methods=["GET", "POST"],
)
@csrf.exempt
def sslcommerz_ipn():
    """Process SSLCOMMERZ server-to-server payment notifications."""

    return _verify_successful_payment()


# -------------------------------------------------------------------
# ShurjoPay deposit payment integration
# -------------------------------------------------------------------

@bp.post("/checkout/<int:booking_id>/pay/shurjopay")
def start_shurjopay_payment(booking_id):
    booking = Booking.query.filter_by(
        id=booking_id,
        project_id=current_project().id,
    ).first_or_404()

    if booking.status != "pending_deposit":
        flash("This booking is not awaiting a deposit payment.", "warning")
        return _checkout_redirect(booking.id)

    amount = Decimal(str(booking.deposit_amount))

    if amount <= 0:
        flash("The deposit amount is invalid.", "danger")
        return _checkout_redirect(booking.id)

    reference = f"AYJ-{booking.id}-{uuid4().hex[:12]}"

    transaction = PaymentTransaction(
        booking_id=booking.id,
        provider="shurjopay",
        merchant_reference=reference,
        amount=amount,
        currency="BDT",
        status="pending",
        idempotency_key=reference,
    )

    db.session.add(transaction)
    db.session.commit()

    try:
        result = shurjopay_create_payment(
            amount=amount,
            order_id=reference,
            return_url=url_for(
                "couple.shurjopay_return",
                _external=True,
            ),
            cancel_url=url_for(
                "couple.shurjopay_cancel",
                _external=True,
            ),
            customer_name=current_user.name or "Ayojon Customer",
            customer_phone=current_user.phone or "01700000000",
            customer_email=current_user.email,
            client_ip=request.remote_addr or "127.0.0.1",
        )

        if (
            str(result.get("customer_order_id")) != reference
            or Decimal(str(result.get("amount"))) != amount
            or str(result.get("currency", "")).upper() != "BDT"
        ):
            raise ShurjoPayError(
                "ShurjoPay returned mismatched checkout details."
            )

        transaction.provider_invoice_number = str(
            result["sp_order_id"]
        )
        db.session.commit()

        return redirect(result["checkout_url"])

    except ShurjoPayError as exc:
        db.session.rollback()
        transaction = db.session.get(PaymentTransaction, transaction.id)
        if transaction and transaction.status == "pending":
            transaction.status = "failed"
            db.session.commit()

        current_app.logger.warning(
            "ShurjoPay initiation failed: %s", exc
        )
        flash(f"Could not start ShurjoPay payment: {exc}", "danger")
        return _checkout_redirect(booking.id)

    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Unexpected ShurjoPay initiation error."
        )
        flash("Could not start the payment. Please try again.", "danger")
        return _checkout_redirect(booking.id)


def _process_shurjopay_callback():
    sp_order_id = (request.args.get("order_id") or "").strip()

    if not sp_order_id:
        return "ShurjoPay order ID is missing.", 400

    transaction = PaymentTransaction.query.filter_by(
        provider="shurjopay",
        provider_invoice_number=sp_order_id,
    ).first()

    if transaction is None:
        return "ShurjoPay payment record not found.", 404

    if transaction.status == "success":
        flash("Deposit payment was already verified.", "success")
        return _checkout_redirect(transaction.booking_id)

    try:
        result = shurjopay_verify_payment(sp_order_id)

        verified_amount = Decimal(str(result.get("amount")))
        discount_amount = Decimal(
            str(result.get("discount_amount", "0") or "0")
        )

        valid = (
            str(result.get("sp_code")) == "1000"
            and str(result.get("order_id")) == sp_order_id
            and str(result.get("customer_order_id"))
                == transaction.merchant_reference
            and str(result.get("currency", "")).upper() == "BDT"
            and verified_amount == Decimal(str(transaction.amount))
            and discount_amount == Decimal("0")
        )

        if not valid:
            if transaction.status == "pending":
                transaction.status = "failed"
                db.session.commit()

            flash(
                "ShurjoPay could not verify this payment as successful.",
                "warning",
            )
            return _checkout_redirect(transaction.booking_id)

        booking = transaction.booking

        transaction.status = "success"
        transaction.provider_transaction_id = (
            str(result.get("bank_trx_id") or "").strip()
            if str(result.get("bank_trx_id") or "").strip() not in ("0", "")
            else sp_order_id
        )
        transaction.verified_at = datetime.utcnow()

        booking.status = "confirmed"
        booking.confirmed_at = datetime.utcnow()

        from ..services.notification_events import deposit_paid
        deposit_paid(transaction)

        db.session.commit()

        flash("ShurjoPay deposit verified. Your booking is confirmed!", "success")
        return _checkout_redirect(booking.id)

    except (ShurjoPayError, InvalidOperation, TypeError, ValueError):
        db.session.rollback()
        current_app.logger.exception(
            "ShurjoPay payment verification failed."
        )
        flash(
            "Payment verification could not be completed. "
            "Your booking has not been confirmed.",
            "warning",
        )
        return _checkout_redirect(transaction.booking_id)

    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Unexpected ShurjoPay callback error."
        )
        flash("Could not complete payment verification.", "danger")
        return _checkout_redirect(transaction.booking_id)


@bp.get("/payments/shurjopay/return")
@csrf.exempt
def shurjopay_return():
    return _process_shurjopay_callback()


@bp.get("/payments/shurjopay/cancel")
@csrf.exempt
def shurjopay_cancel():
    return _process_shurjopay_callback()
