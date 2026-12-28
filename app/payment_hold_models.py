"""Pay-within-24-hours add-on: one row per booking that is waiting for its deposit.

state: "open"      the couple has until pay_by to pay the deposit
       "paid"      the deposit was paid in time (booking confirmed)
       "released"  the time ran out, the booking was cancelled and the vendor's date is free again
       "closed"    the booking ended some other way (declined, cancelled by someone) before the deadline
"""
from .extensions import db
from .models import utcnow

OPEN, PAID, RELEASED, CLOSED = "open", "paid", "released", "closed"


class PaymentHold(db.Model):
    __tablename__ = "payment_holds"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id", ondelete="CASCADE"),
                           nullable=False, unique=True)
    pay_by = db.Column(db.DateTime, nullable=False)
    state = db.Column(db.String(10), nullable=False, default=OPEN, server_default=OPEN, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    closed_at = db.Column(db.DateTime, nullable=True)

    booking = db.relationship("Booking")
