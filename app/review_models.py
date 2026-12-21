"""Module 3, member 1: Verified Reviews & Ratings.

A review belongs to one COMPLETED booking request (booking_models.COMPLETED), so only a couple who
really booked the vendor can write one, and only one per booking. The vendor's average stars and
number of reviews are kept in VendorProfile.rating_avg / rating_count (see app/services/reviews.py).
"""
from .extensions import db
from .models import utcnow

MIN_STARS = 1
MAX_STARS = 5
MAX_TEXT = 1000


class Review(db.Model):
    __tablename__ = "reviews"
    __table_args__ = (
        db.CheckConstraint(f"rating >= {MIN_STARS} AND rating <= {MAX_STARS}", name="rating_range"),
    )

    id = db.Column(db.Integer, primary_key=True)
    booking_request_id = db.Column(db.Integer, db.ForeignKey("booking_requests.id", ondelete="CASCADE"),
                                   nullable=False, unique=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    rating = db.Column(db.Integer, nullable=False)
    text = db.Column(db.Text, nullable=False, default="", server_default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    booking = db.relationship("BookingRequest")
    vendor = db.relationship("VendorProfile")
    author = db.relationship("User")

    @property
    def author_name(self):
        """First name and initial only, for example 'Nusrat J.'."""
        parts = (self.author.name if self.author else "").split()
        if not parts:
            return "A couple"
        return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0]}."
