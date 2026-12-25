"""Couple payment history and printable invoices."""

from decimal import Decimal

from flask import abort, render_template

from ..models import Booking, PaymentTransaction
from . import bp, current_project


@bp.get("/payment-history")
def payment_history():
    rows = (
        PaymentTransaction.query
        .join(Booking, PaymentTransaction.booking_id == Booking.id)
        .filter(Booking.project_id == current_project().id)
        .order_by(PaymentTransaction.created_at.desc())
        .all()
    )

    return render_template(
        "couple/payment_history.html",
        payments=rows,
    )


@bp.get("/invoices/<int:payment_id>")
def payment_invoice(payment_id):
    payment = (
        PaymentTransaction.query
        .join(Booking, PaymentTransaction.booking_id == Booking.id)
        .filter(
            PaymentTransaction.id == payment_id,
            Booking.project_id == current_project().id,
            PaymentTransaction.status == "success",
        )
        .first()
    )

    if payment is None:
        abort(404)

    booking = payment.booking

    total_paid = sum(
        (
            Decimal(str(item.amount))
            for item in booking.payments
            if item.status == "success"
        ),
        Decimal("0.00"),
    )

    total_amount = Decimal(str(booking.agreed_amount))
    remaining_amount = max(
        total_amount - total_paid,
        Decimal("0.00"),
    )

    return render_template(
        "couple/payment_invoice.html",
        payment=payment,
        booking=booking,
        total_paid=total_paid,
        total_amount=total_amount,
        remaining_amount=remaining_amount,
    )
