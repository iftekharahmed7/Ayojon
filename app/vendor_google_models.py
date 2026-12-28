"""Vendor Google Calendar sync (add-on for Module 3, feature 4).

VendorGoogleLink   the vendor's answer to "sync my calendar with Google?" and, when the answer is
                   yes, the link to their Google account. The tokens are stored encrypted.
                   choice = "connected" (yes) or "declined" (no thanks). No row = not asked yet,
                   so the pop-up is shown.
VendorGoogleEvent  one event Ayojon put in the vendor's Google Calendar for one accepted booking,
                   so it can be updated or removed later.

These tables are separate from the couple's calendar tables (app/calendar_models.py).
"""
from .extensions import db
from .models import utcnow

CONNECTED = "connected"
DECLINED = "declined"


class VendorGoogleLink(db.Model):
    __tablename__ = "vendor_google_links"

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id", ondelete="CASCADE"),
                          nullable=False, unique=True)
    choice = db.Column(db.String(12), nullable=False)
    google_email = db.Column(db.String(255), nullable=False, default="", server_default="")
    refresh_token = db.Column(db.Text, nullable=True)              # encrypted
    access_token = db.Column(db.Text, nullable=True)               # encrypted
    token_expires_at = db.Column(db.DateTime, nullable=True)
    calendar_id = db.Column(db.String(255), nullable=True)         # the "Ayojon bookings" calendar
    decided_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_synced_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.String(255), nullable=False, default="", server_default="")

    vendor = db.relationship("VendorProfile")
    events = db.relationship("VendorGoogleEvent", back_populates="link", cascade="all, delete-orphan")

    @property
    def is_connected(self):
        return self.choice == CONNECTED and bool(self.refresh_token)


class VendorGoogleEvent(db.Model):
    __tablename__ = "vendor_google_events"
    __table_args__ = (db.UniqueConstraint("link_id", "booking_id"),)

    id = db.Column(db.Integer, primary_key=True)
    link_id = db.Column(db.Integer, db.ForeignKey("vendor_google_links.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking_requests.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    google_event_id = db.Column(db.String(255), nullable=False)
    html_link = db.Column(db.String(500), nullable=False, default="", server_default="")
    fingerprint = db.Column(db.String(64), nullable=False)         # changes when the event's details change
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    link = db.relationship("VendorGoogleLink", back_populates="events")
    booking = db.relationship("BookingRequest")
