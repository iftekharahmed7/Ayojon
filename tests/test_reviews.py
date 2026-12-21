"""Module 3, member 1: Verified Reviews & Ratings."""
from datetime import timedelta

import pytest

from app import booking_models as b
from app.booking_models import BookingRequest
from app.extensions import db
from app.models import Notification, User, VendorProfile, WeddingProject
from app.review_models import Review
from app.seed import DEMO_PASSWORD, seed_demo
from app.utils import today_bd

from .conftest import login, logout, make_couple


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()


def vendor_of(app, email="shapla@ayojon.test"):
    with app.app_context():
        return (VendorProfile.query.join(User, VendorProfile.user_id == User.id)
                .filter(User.email == email).one().id)


def booking(app, status=b.COMPLETED, email="shapla@ayojon.test", couple="couple@ayojon.test", days_ago=3):
    """A booking of the demo couple with this status. Returns its id."""
    vendor_id = vendor_of(app, email)
    with app.app_context():
        project = WeddingProject.query.join(User).filter(User.email == couple).one()
        row = BookingRequest(project_id=project.id, vendor_id=vendor_id, guest_count=200, status=status,
                             service_date=today_bd() - timedelta(days=days_ago), package_name="Evening Hall Booking")
        db.session.add(row)
        db.session.commit()
        return row.id


def as_couple(client, email="couple@ayojon.test"):
    logout(client)
    login(client, email, DEMO_PASSWORD)


def review(client, booking_id, rating="5", text="Lovely hall and kind staff."):
    return client.post(f"/couple/bookings/{booking_id}/review", data={"rating": rating, "text": text},
                       follow_redirects=True)


def rating_of(app, vendor_id):
    with app.app_context():
        vendor = db.session.get(VendorProfile, vendor_id)
        return vendor.rating_avg, vendor.rating_count


def test_only_completed_bookings_can_be_reviewed(app, client, demo):
    vendor_id = vendor_of(app)
    accepted = booking(app, status=b.ACCEPTED, days_ago=-10)
    as_couple(client)
    html = client.get(f"/couple/bookings/{accepted}/review", follow_redirects=True).get_data(as_text=True)
    assert "after they mark your booking as completed" in html
    review(client, accepted)
    assert rating_of(app, vendor_id) == (None, 0)
    with app.app_context():
        assert Review.query.count() == 0


def test_review_updates_the_vendor_rating_and_shows_on_the_profile(app, client, demo):
    vendor_id = vendor_of(app)
    first, second = booking(app), booking(app, days_ago=40)
    as_couple(client)
    html = client.get("/couple/bookings").get_data(as_text=True)
    assert "Write a review" in html
    html = review(client, first, "5", "Lovely hall and kind staff.").get_data(as_text=True)
    assert "Your review is on the vendor&#39;s page" in html and "Lovely hall and kind staff." in html
    assert "Verified booking" in html and "Nusrat J." in html                   # first name and initial only
    review(client, second, "2", "The generator failed.")
    assert rating_of(app, vendor_id) == (3.5, 2)
    # Search and the vendor page use the same numbers.
    assert "3.5" in client.get("/vendors?category=").get_data(as_text=True)


def test_one_review_per_booking_and_it_can_be_changed_and_deleted(app, client, demo):
    vendor_id = vendor_of(app)
    booking_id = booking(app)
    as_couple(client)
    review(client, booking_id, "3")
    html = review(client, booking_id, "4", "Better than I first wrote.").get_data(as_text=True)
    assert "Your review was updated" in html
    with app.app_context():
        assert Review.query.count() == 1
    assert rating_of(app, vendor_id) == (4.0, 1)
    assert "Change my review" in client.get("/couple/bookings").get_data(as_text=True)
    client.post(f"/couple/bookings/{booking_id}/review/delete")
    assert rating_of(app, vendor_id) == (None, 0)


@pytest.mark.parametrize("rating, text, message", [
    ("", "ok", "Choose from 1 to 5 stars."),
    ("6", "ok", "Choose from 1 to 5 stars."),
    ("abc", "ok", "Choose from 1 to 5 stars."),
    ("4", "x" * 1001, "under 1000 characters"),
])
def test_review_form_is_checked(app, client, demo, rating, text, message):
    booking_id = booking(app)
    as_couple(client)
    assert message in review(client, booking_id, rating, text).get_data(as_text=True)
    with app.app_context():
        assert Review.query.count() == 0


def test_other_couples_cannot_review_or_delete(app, client, demo):
    booking_id = booking(app)
    as_couple(client)
    review(client, booking_id)
    logout(client)
    make_couple(client, "other@example.com")
    assert client.get(f"/couple/bookings/{booking_id}/review").status_code == 404
    assert client.post(f"/couple/bookings/{booking_id}/review/delete").status_code == 404
    with app.app_context():
        assert Review.query.count() == 1


def test_vendor_is_told_and_sees_the_reviews(app, client, demo):
    booking_id = booking(app)
    as_couple(client)
    review(client, booking_id, "4", "Clean and on time.")
    logout(client)
    login(client, "shapla@ayojon.test", DEMO_PASSWORD)
    html = client.get("/vendor/reviews").get_data(as_text=True)
    assert "Clean and on time." in html and "4.0" in html
    with app.app_context():
        assert Notification.query.filter_by(title="New review").count() == 1


def test_completing_a_booking_asks_the_couple_for_a_review(app, client, demo):
    booking_id = booking(app, status=b.ACCEPTED, days_ago=1)
    logout(client)
    login(client, "shapla@ayojon.test", DEMO_PASSWORD)
    client.post(f"/vendor/requests/{booking_id}/complete")
    with app.app_context():
        note = Notification.query.filter_by(title="Booking completed - please leave a review").one()
        assert note.link.endswith(f"/couple/bookings/{booking_id}/review")
