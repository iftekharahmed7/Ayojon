"""Module 3, member 1: Verified Reviews & Ratings - the rules.

- Only the couple who made a booking can review it, and only after the vendor marked it COMPLETED
  (the status word from app/booking_models.py).
- One review per booking. The couple can change or delete it.
- VendorProfile.rating_avg and rating_count are worked out again from the reviews after every
  change, so the stars in search, the vendor page and package comparison are always real.
"""
from sqlalchemy import func

from .. import booking_models as b
from ..extensions import db
from ..models import VendorProfile
from ..review_models import MAX_STARS, MAX_TEXT, MIN_STARS, Review
from ..utils import clean_multiline


class ReviewError(Exception):
    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


def can_review(booking, user):
    """True when this user is the couple of this booking and the booking is completed."""
    return (user is not None and user.is_couple and booking.project.user_id == user.id
            and booking.status == b.COMPLETED)


def review_of(booking):
    return Review.query.filter_by(booking_request_id=booking.id).first()


def read_form(form):
    """(rating, text) from a review form. Raises ReviewError."""
    try:
        rating = int(form.get("rating", ""))
    except ValueError:
        rating = None
    if rating is None or not MIN_STARS <= rating <= MAX_STARS:
        raise ReviewError(f"Choose from {MIN_STARS} to {MAX_STARS} stars.", "rating")
    text = clean_multiline(form.get("text"))
    if len(text) > MAX_TEXT:
        raise ReviewError(f"Please keep the review under {MAX_TEXT} characters.", "text")
    return rating, text


def save_review(booking, user, rating, text):
    """Create or change the review of this booking. Returns (review, is_new)."""
    if not can_review(booking, user):
        raise ReviewError("You can review a vendor after they mark your booking as completed.")
    review = review_of(booking)
    is_new = review is None
    if is_new:
        review = Review(booking=booking, vendor_id=booking.vendor_id, user_id=user.id)
        db.session.add(review)
    review.rating, review.text = rating, text
    db.session.flush()
    recalculate(booking.vendor_id)
    from .notification_events import review_posted
    review_posted(review, is_new)
    db.session.commit()
    return review, is_new


def delete_review(review):
    vendor_id = review.vendor_id
    db.session.delete(review)
    db.session.flush()
    recalculate(vendor_id)
    db.session.commit()


def recalculate(vendor_id):
    """Work out the vendor's average stars and number of reviews again."""
    average, count = (db.session.query(func.avg(Review.rating), func.count(Review.id))
                      .filter(Review.vendor_id == vendor_id).one())
    vendor = db.session.get(VendorProfile, vendor_id)
    if vendor is None:
        return
    vendor.rating_count = int(count or 0)
    vendor.rating_avg = round(float(average), 2) if count else None


def reviews_of_vendor(vendor_id, limit=None):
    query = Review.query.filter_by(vendor_id=vendor_id).order_by(Review.created_at.desc(), Review.id.desc())
    return query.limit(limit).all() if limit else query.all()


def star_counts(vendor_id):
    """{5: how many 5-star reviews, 4: ..., 1: ...}"""
    rows = dict(db.session.query(Review.rating, func.count(Review.id))
                .filter(Review.vendor_id == vendor_id).group_by(Review.rating).all())
    return {stars: rows.get(stars, 0) for stars in range(MAX_STARS, MIN_STARS - 1, -1)}
