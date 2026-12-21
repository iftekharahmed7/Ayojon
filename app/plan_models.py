"""Module 3, member 1: Vendor Plans & Featured Listings.

VendorProfile.plan / plan_expires_on (in models.py) say which plan a vendor is on.
PlanPayment       one payment for a plan (bKash, or the demo page in development)
VendorProfileView how many times a vendor's public page was opened on one day (for analytics)
"""
from .extensions import db
from .models import utcnow

# Payment status words
PENDING = "pending"        # sent to bKash, waiting for the vendor to finish
PAID = "paid"
FAILED = "failed"
CANCELLED = "cancelled"

STATUS_LABELS = {PENDING: "Waiting for payment", PAID: "Paid", FAILED: "Failed", CANCELLED: "Cancelled"}
STATUS_TAG = {PENDING: "tag-pending", PAID: "tag-approved", FAILED: "tag-rejected", CANCELLED: "tag-off"}


class PlanPayment(db.Model):
    __tablename__ = "plan_payments"

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    plan = db.Column(db.String(20), nullable=False)
    months = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    provider = db.Column(db.String(20), nullable=False)        # "bkash" or "demo"
    # Our own number, sent to bKash as merchantInvoiceNumber and printed on the receipt.
    invoice_number = db.Column(db.String(40), nullable=False, unique=True)
    payment_id = db.Column(db.String(100), nullable=True, unique=True)   # bKash paymentID
    trx_id = db.Column(db.String(100), nullable=True, unique=True)       # bKash transaction id
    status = db.Column(db.String(20), nullable=False, default=PENDING, index=True)
    # Filled in when the payment is paid: the days the plan covers.
    period_start = db.Column(db.Date, nullable=True)
    period_end = db.Column(db.Date, nullable=True)
    receipt_emailed = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    paid_at = db.Column(db.DateTime, nullable=True)

    vendor = db.relationship("VendorProfile")

    @property
    def status_label(self):
        return STATUS_LABELS.get(self.status, self.status)

    @property
    def status_tag(self):
        return STATUS_TAG.get(self.status, "")


class VendorProfileView(db.Model):
    """Profile views of one vendor on one day."""
    __tablename__ = "vendor_profile_views"
    __table_args__ = (db.UniqueConstraint("vendor_id", "day"),)

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    day = db.Column(db.Date, nullable=False)
    views = db.Column(db.Integer, nullable=False, default=0)
