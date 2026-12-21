"""Module 3, member 1: Verified Reviews & Ratings - the couple's pages.

/couple/bookings/<id>/review         write or change the review of a completed booking
/couple/bookings/<id>/review/delete  delete it (POST)
The rules are in app/services/reviews.py.
"""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..booking_models import BookingRequest
from ..extensions import db
from ..review_models import MAX_STARS, MAX_TEXT, MIN_STARS
from ..services import reviews as service
from . import bp, current_project


def _my_booking_or_404(booking_id):
    booking = db.session.get(BookingRequest, booking_id)
    if booking is None or booking.project_id != current_project().id:
        abort(404)
    return booking


@bp.route("/bookings/<int:booking_id>/review", methods=["GET", "POST"])
def review_form(booking_id):
    booking = _my_booking_or_404(booking_id)
    if not service.can_review(booking, current_user):
        flash("You can review a vendor after they mark your booking as completed.", "warning")
        return redirect(url_for("couple.bookings"))
    review = service.review_of(booking)
    form = {"rating": review.rating if review else "", "text": review.text if review else ""}
    errors = {}
    if request.method == "POST":
        form = {"rating": request.form.get("rating", ""), "text": request.form.get("text", "")}
        try:
            rating, text = service.read_form(request.form)
            _review, is_new = service.save_review(booking, current_user, rating, text)
        except service.ReviewError as exc:
            db.session.rollback()
            errors[exc.field or "rating"] = exc.message
        else:
            flash("Thank you. Your review is on the vendor's page." if is_new else "Your review was updated.",
                  "success")
            return redirect(url_for("main.vendor_detail", vendor_id=booking.vendor_id) + "#reviews")
    return render_template("couple/review_form.html", booking=booking, review=review, form=form, errors=errors,
                           stars=range(MAX_STARS, MIN_STARS - 1, -1), max_text=MAX_TEXT)


@bp.route("/bookings/<int:booking_id>/review/delete", methods=["POST"])
def review_delete(booking_id):
    booking = _my_booking_or_404(booking_id)
    review = service.review_of(booking)
    if review is None or review.user_id != current_user.id:
        abort(404)
    service.delete_review(review)
    flash("Your review was deleted.", "success")
    return redirect(url_for("couple.bookings"))
