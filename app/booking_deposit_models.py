"""Booking deposit add-on: the deposit a couple pays to keep a date the vendor accepted.

One row per accepted booking request. state: "unpaid" (24 hours to pay), "paid" (booking confirmed),
"released" (not paid in time, request cancelled, date free), "closed" (cancelled or replaced before the deadline).
"""
from .extensions import db
from .models import utcnow

UNPAID, PAID, RELEASED, CLOSED = "unpaid", "paid", "released", "closed"


class BookingDeposit(db.Model):
    __tablename__ = "booking_deposits"

    id = db.Column(db.Integer, primary_key=True)
    booking_request_id = db.Column(db.Integer, db.ForeignKey("booking_requests.id", ondelete="CASCADE"),
                                   nullable=False, unique=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    pay_by = db.Column(db.DateTime, nullable=False)
    state = db.Column(db.String(10), nullable=False, default=UNPAID, server_default=UNPAID, index=True)
    provider = db.Column(db.String(30), nullable=True)
    payment_id = db.Column(db.String(100), nullable=True, index=True)       # the gateway's paymentID of the latest try
    merchant_reference = db.Column(db.String(100), nullable=True)
    transaction_id = db.Column(db.String(150), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    paid_at = db.Column(db.DateTime, nullable=True)

    booking_request = db.relationship("BookingRequest")
