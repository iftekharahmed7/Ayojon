"""Module 3, feature 4: booking requests and the vendor availability calendar."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app import booking_models as b
from app.booking_models import BookingRequest
from app.extensions import db
from app.models import Package, User, VendorBookedDate, VendorProfile, WeddingProject
from app.seed import DEMO_PASSWORD, seed_demo
from app.services import bookings as service
from app.utils import today_bd

from .conftest import login, logout, make_couple

DAY = today_bd() + timedelta(days=60)           # a date when the demo vendor Shapla is free


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()


def vendor_ids(app, email="shapla@ayojon.test"):
    """(vendor profile id, id of its first package)"""
    with app.app_context():
        vendor = (VendorProfile.query.join(User, VendorProfile.user_id == User.id)
                  .filter(User.email == email).one())
        return vendor.id, vendor.packages[0].id


def as_couple(client):
    logout(client)
    login(client, "couple@ayojon.test", DEMO_PASSWORD)


def as_vendor(client, email="shapla@ayojon.test"):
    logout(client)
    login(client, email, DEMO_PASSWORD)


def ask(client, app, day=DAY, guests="350", package=True, message="Please keep this date.", email="shapla@ayojon.test"):
    vendor_id, package_id = vendor_ids(app, email)
    data = {"vendor_id": str(vendor_id), "date": day.isoformat(), "guests": guests, "message": message,
            "package": str(package_id) if package else ""}
    return client.post("/couple/bookings/new", data=data, follow_redirects=True)


def only_booking(app):
    with app.app_context():
        row = BookingRequest.query.order_by(BookingRequest.id.desc()).first()
        return row.id, row.status


def busy_dates(app, vendor_id):
    with app.app_context():
        return {row.date for row in VendorBookedDate.query.filter_by(vendor_id=vendor_id)}


def page(client, url):
    response = client.get(url)
    assert response.status_code == 200
    return response.get_data(as_text=True)


# ----- the couple asks ------------------------------------------------------------------------------------
def test_couple_sends_a_request_and_sees_it(app, client, demo):
    as_couple(client)
    html = ask(client, app).get_data(as_text=True)
    assert "Request sent to Shapla Convention Hall" in html
    assert "Evening Hall Booking" in html and "Waiting for the vendor" in html
    with app.app_context():
        row = BookingRequest.query.one()
        assert row.status == b.PENDING and row.service_date == DAY and row.guest_count == 350
        assert row.package_name == "Evening Hall Booking" and row.estimated_cost == Decimal("180000.00")
        assert not VendorBookedDate.query.filter_by(date=DAY).count()       # nothing is blocked until the vendor accepts


def test_request_form_opens_from_a_vendor_page(app, client, demo):
    as_couple(client)
    vendor_id, package_id = vendor_ids(app)
    html = page(client, f"/couple/bookings/new?vendor_id={vendor_id}&package={package_id}&date={DAY.isoformat()}")
    assert "Request a booking" in html and "Shapla Convention Hall" in html and DAY.isoformat() in html
    detail = page(client, f"/vendors/{vendor_id}")
    assert "Request a booking" in detail and "Request booking" in detail
    logout(client)
    assert "Request a booking" not in page(client, f"/vendors/{vendor_id}")       # logged-out visitors do not get the button


def test_request_needs_a_real_vendor(app, client, demo):
    as_couple(client)
    html = client.get("/couple/bookings/new", follow_redirects=True).get_data(as_text=True)
    assert "Choose a vendor first" in html
    assert "Choose a vendor first" in client.get("/couple/bookings/new?vendor_id=99999", follow_redirects=True).get_data(as_text=True)


@pytest.mark.parametrize("day_offset, guests, expected", [
    (-1, "100", "Choose today or a later date."),
    (None, "100", "Choose a date."),
    (60, "0", "Enter the number of guests"),
    (60, "abc", "Enter the number of guests"),
    (90, "100", "not free"),          # Shapla is booked 90 days from now in the demo data
])
def test_request_is_checked(app, client, demo, day_offset, guests, expected):
    as_couple(client)
    vendor_id, _ = vendor_ids(app)
    data = {"vendor_id": str(vendor_id), "guests": guests, "date": ""}
    if day_offset is not None:
        data["date"] = (today_bd() + timedelta(days=day_offset)).isoformat()
    html = client.post("/couple/bookings/new", data=data).get_data(as_text=True)
    assert expected in html
    with app.app_context():
        assert BookingRequest.query.count() == 0


def test_same_request_twice_is_refused(app, client, demo):
    as_couple(client)
    ask(client, app)
    assert "already have a request" in ask(client, app).get_data(as_text=True)
    with app.app_context():
        assert BookingRequest.query.count() == 1


# ----- the vendor answers --------------------------------------------------------------------------------------
def test_accepting_blocks_the_date_and_stops_double_booking(app, client, demo):
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    vendor_id, _ = vendor_ids(app)

    as_vendor(client)
    assert "Nusrat" in page(client, "/vendor/requests")
    html = client.post(f"/vendor/requests/{booking_id}/accept", follow_redirects=True).get_data(as_text=True)
    assert "Request accepted" in html
    assert only_booking(app) == (booking_id, b.ACCEPTED)
    assert DAY in busy_dates(app, vendor_id)
    assert "Booked" in page(client, f"/vendor/calendar?month={DAY:%Y-%m}")

    # another couple cannot ask for the same date any more
    logout(client)
    make_couple(client, email="second@example.com")
    vendor_id, package_id = vendor_ids(app)
    html = client.post("/couple/bookings/new", data={"vendor_id": str(vendor_id), "date": DAY.isoformat(),
                                                     "guests": "100"}).get_data(as_text=True)
    assert "not free" in html


def test_second_pending_request_for_a_taken_date_cannot_be_accepted(app, client, demo):
    as_couple(client)
    ask(client, app)
    first, _ = only_booking(app)
    logout(client)
    make_couple(client, email="second@example.com")
    ask(client, app)                                                         # both asked while the date was still free
    second, _ = only_booking(app)
    as_vendor(client)
    client.post(f"/vendor/requests/{first}/accept")
    html = client.post(f"/vendor/requests/{second}/accept", follow_redirects=True).get_data(as_text=True)
    assert "already booked" in html
    assert only_booking(app) == (second, b.PENDING)


def test_vendor_can_decline_with_a_note(app, client, demo):
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    as_vendor(client)
    client.post(f"/vendor/requests/{booking_id}/decline", data={"note": "Closed for repairs"})
    assert only_booking(app) == (booking_id, b.DECLINED)
    as_couple(client)
    html = page(client, "/couple/bookings")
    assert "Declined" in html and "Closed for repairs" in html
    assert not busy_dates(app, vendor_ids(app)[0]) & {DAY}


def test_alternative_date_flow(app, client, demo):
    other = DAY + timedelta(days=3)
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    vendor_id, _ = vendor_ids(app)
    as_vendor(client)
    html = client.post(f"/vendor/requests/{booking_id}/propose", data={"date": other.isoformat(), "note": "This one works"},
                       follow_redirects=True).get_data(as_text=True)
    assert "Another date suggested" in html
    assert only_booking(app) == (booking_id, b.ALTERNATIVE)
    assert DAY not in busy_dates(app, vendor_id) and other not in busy_dates(app, vendor_id)   # nothing is blocked while the couple decides

    as_couple(client)
    assert "Needs your answer" in page(client, "/couple/bookings") and other.isoformat() in page(client, "/couple/bookings")
    html = client.post(f"/couple/bookings/{booking_id}/accept-date", follow_redirects=True).get_data(as_text=True)
    assert "New date accepted" in html
    with app.app_context():
        row = db.session.get(BookingRequest, booking_id)
        assert row.status == b.ACCEPTED and row.service_date == other and row.alternative_date is None
    assert other in busy_dates(app, vendor_id) and DAY not in busy_dates(app, vendor_id)


def test_alternative_must_be_a_free_future_date(app, client, demo):
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    as_vendor(client)
    taken = today_bd() + timedelta(days=90)                                  # blocked in the demo data
    for day, text in [(taken, "not free"), (DAY, "already asked for"), (today_bd() - timedelta(days=1), "later date")]:
        html = client.post(f"/vendor/requests/{booking_id}/propose", data={"date": day.isoformat()},
                           follow_redirects=True).get_data(as_text=True)
        assert text in html
    assert only_booking(app) == (booking_id, b.PENDING)


def test_cancelling_an_accepted_booking_frees_the_date(app, client, demo):
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    vendor_id, _ = vendor_ids(app)
    as_vendor(client)
    client.post(f"/vendor/requests/{booking_id}/accept")
    assert DAY in busy_dates(app, vendor_id)
    as_couple(client)
    client.post(f"/couple/bookings/{booking_id}/cancel")
    assert only_booking(app) == (booking_id, b.CANCELLED)
    assert DAY not in busy_dates(app, vendor_id)
    assert "Request sent" in ask(client, app).get_data(as_text=True)         # the date can be asked for again


def test_vendor_cancels_an_accepted_booking_but_cannot_cancel_a_pending_one(app, client, demo):
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    as_vendor(client)
    html = client.post(f"/vendor/requests/{booking_id}/cancel", follow_redirects=True).get_data(as_text=True)
    assert "cannot cancel" in html and only_booking(app)[1] == b.PENDING
    client.post(f"/vendor/requests/{booking_id}/accept")
    client.post(f"/vendor/requests/{booking_id}/cancel")
    assert only_booking(app)[1] == b.CANCELLED and DAY not in busy_dates(app, vendor_ids(app)[0])


def test_completed_only_after_the_date(app, client, demo):
    vendor_id, _ = vendor_ids(app)
    with app.app_context():
        project = WeddingProject.query.one()
        past = BookingRequest(project_id=project.id, vendor_id=vendor_id, service_date=today_bd() - timedelta(days=2),
                              guest_count=100, status=b.ACCEPTED)
        future = BookingRequest(project_id=project.id, vendor_id=vendor_id, service_date=DAY, guest_count=100,
                                status=b.ACCEPTED)
        db.session.add_all([past, future])
        db.session.commit()
        past_id, future_id = past.id, future.id
    as_vendor(client)
    html = client.post(f"/vendor/requests/{future_id}/complete", follow_redirects=True).get_data(as_text=True)
    assert "mark this completed from" in html
    client.post(f"/vendor/requests/{past_id}/complete")
    with app.app_context():
        assert db.session.get(BookingRequest, past_id).status == b.COMPLETED
        assert db.session.get(BookingRequest, future_id).status == b.ACCEPTED


def test_status_listeners_are_told_and_cannot_break_a_booking(app, client, demo):
    calls = []

    def spy(booking, old, new, actor):
        calls.append((old, new, actor))

    def broken(booking, old, new, actor):
        raise RuntimeError("a teammate's bug")

    service.on_status_change(broken)
    service.on_status_change(spy)
    try:
        as_couple(client)
        ask(client, app)
        booking_id, _ = only_booking(app)
        as_vendor(client)
        client.post(f"/vendor/requests/{booking_id}/accept")
        assert only_booking(app)[1] == b.ACCEPTED
    finally:
        service._listeners.remove(broken)
        service._listeners.remove(spy)
    assert calls == [(None, "pending", "couple"), ("pending", "accepted", "vendor")]


# ----- the calendar ------------------------------------------------------------------------------------------------
def test_vendor_blocks_and_frees_a_date(app, client, demo):
    vendor_id, _ = vendor_ids(app)
    as_vendor(client)
    html = client.post("/vendor/calendar/block", data={"date": DAY.isoformat()}, follow_redirects=True).get_data(as_text=True)
    assert "marked as busy" in html and DAY in busy_dates(app, vendor_id)
    assert "already booked" in client.post("/vendor/calendar/block", data={"date": DAY.isoformat()},
                                           follow_redirects=True).get_data(as_text=True)
    # a couple cannot ask for a busy date
    as_couple(client)
    assert "not free" in ask(client, app).get_data(as_text=True)
    as_vendor(client)
    with app.app_context():
        row_id = VendorBookedDate.query.filter_by(vendor_id=vendor_id, date=DAY).one().id
    client.post(f"/vendor/calendar/unblock/{row_id}")
    assert DAY not in busy_dates(app, vendor_id)
    assert "Choose today or a later date" in client.post("/vendor/calendar/block", data={"date": "2020-01-01"},
                                                         follow_redirects=True).get_data(as_text=True)


def test_a_date_with_an_accepted_booking_cannot_be_unblocked(app, client, demo):
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    vendor_id, _ = vendor_ids(app)
    as_vendor(client)
    client.post(f"/vendor/requests/{booking_id}/accept")
    with app.app_context():
        row_id = VendorBookedDate.query.filter_by(vendor_id=vendor_id, date=DAY).one().id
    for url in (f"/vendor/calendar/unblock/{row_id}", f"/vendor/booked-dates/{row_id}/delete"):      # calendar and dashboard
        html = client.post(url, follow_redirects=True).get_data(as_text=True)
        assert "belongs to an accepted booking" in html
        assert DAY in busy_dates(app, vendor_id)


def test_calendar_pages_open_and_survive_odd_months(app, client, demo):
    as_vendor(client)
    for month in ("", "2030-02", "garbage", "2027-13", "1900-01"):
        assert "Availability calendar" in page(client, f"/vendor/calendar?month={month}")
    assert "Booking requests" in page(client, "/vendor/requests")


# ----- who can see what -----------------------------------------------------------------------------------------------
def test_pages_need_the_right_role(app, client, demo):
    for url in ("/couple/bookings", "/vendor/requests", "/vendor/calendar"):
        assert client.get(url).status_code == 302                                    # not logged in
    as_couple(client)
    assert client.get("/vendor/requests").status_code == 403
    assert client.get("/vendor/calendar").status_code == 403
    as_vendor(client)
    assert client.get("/couple/bookings").status_code == 403


def test_nobody_can_touch_someone_elses_booking(app, client, demo):
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    # another couple
    logout(client)
    make_couple(client, email="second@example.com")
    assert client.post(f"/couple/bookings/{booking_id}/cancel").status_code == 404
    assert client.post(f"/couple/bookings/{booking_id}/accept-date").status_code == 404
    # another vendor
    as_vendor(client, "rupali@ayojon.test")
    for action in ("accept", "decline", "propose", "complete", "cancel"):
        assert client.post(f"/vendor/requests/{booking_id}/{action}").status_code == 404
    assert only_booking(app) == (booking_id, b.PENDING)


def test_booking_survives_a_deleted_package(app, client, demo):
    as_couple(client)
    ask(client, app)
    booking_id, _ = only_booking(app)
    _, package_id = vendor_ids(app)
    with app.app_context():
        db.session.delete(db.session.get(Package, package_id))
        db.session.commit()
        row = db.session.get(BookingRequest, booking_id)
        assert row.package_id is None and row.package_name == "Evening Hall Booking"
    assert "Evening Hall Booking" in page(client, "/couple/bookings")
