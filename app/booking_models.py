"""Module 3, feature 4: booking requests (Availability Calendar & Booking Request Management).

A couple asks one vendor for one date. The vendor accepts, declines or proposes another date.
An accepted booking blocks that date on the vendor calendar (a VendorBookedDate row, the same
table the vendor search already reads), so nobody can be double booked.

THE STATUS WORDS BELOW ARE THE CONTRACT with the other Module 3 features:
  reviews        only for COMPLETED bookings
  payments       a deposit is paid once a booking is ACCEPTED
  commission     calculated for COMPLETED bookings
  notifications  listen for status changes (see app/services/bookings.py, on_status_change)
Please do not invent other spellings.
"""
from .extensions import db
from .models import utcnow

# ----- the status words -------------------------------------------------------------
PENDING = "pending"                    # the couple asked, the vendor has not answered
ACCEPTED = "accepted"                  # the vendor said yes; the date is blocked
DECLINED = "declined"                  # the vendor said no
ALTERNATIVE = "alternative_proposed"   # the vendor suggested another date; the couple decides
COMPLETED = "completed"                # the vendor marked an accepted booking as done
CANCELLED = "cancelled"                # the couple (or the vendor, after accepting) cancelled

ALIVE = (PENDING, ALTERNATIVE, ACCEPTED)       # still open
HOLDS_DATE = (ACCEPTED, COMPLETED)             # these keep the vendor's date blocked

STATUS_LABELS = {
    PENDING: "Waiting for the vendor",
    ACCEPTED: "Accepted",
    DECLINED: "Declined",
    ALTERNATIVE: "Another date suggested",
    COMPLETED: "Completed",
    CANCELLED: "Cancelled",
}
STATUS_TAG = {
    PENDING: "tag-pending",
    ACCEPTED: "tag-approved",
    DECLINED: "tag-rejected",
    ALTERNATIVE: "tag-pending",
    COMPLETED: "tag-approved",
    CANCELLED: "tag-off",
}


class BookingRequest(db.Model):
    __tablename__ = "booking_requests"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("wedding_projects.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    # The package the couple asked about (optional). The name and cost are copied here so the
    # request still reads correctly if the vendor later edits or deletes the package.
    package_id = db.Column(db.Integer, db.ForeignKey("packages.id", ondelete="SET NULL"), nullable=True)
    package_name = db.Column(db.String(120), nullable=False, default="", server_default="")
    estimated_cost = db.Column(db.Numeric(14, 2), nullable=True)

    service_date = db.Column(db.Date, nullable=False, index=True)
    guest_count = db.Column(db.Integer, nullable=False)
    message = db.Column(db.Text, nullable=False, default="", server_default="")

    status = db.Column(db.String(20), nullable=False, default=PENDING, index=True)
    vendor_note = db.Column(db.Text, nullable=False, default="", server_default="")
    alternative_date = db.Column(db.Date, nullable=True)       # only while status is ALTERNATIVE
    decided_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    project = db.relationship("WeddingProject")
    vendor = db.relationship("VendorProfile")
    package = db.relationship("Package")

    @property
    def status_label(self):
        return STATUS_LABELS.get(self.status, self.status)

    @property
    def status_tag(self):
        return STATUS_TAG.get(self.status, "")

    @property
    def is_alive(self):
        return self.status in ALIVE
