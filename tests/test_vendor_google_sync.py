"""Vendor Google Calendar sync (add-on for Module 3, feature 4). No test touches the internet:
the function that sends requests (_send) is replaced by a fake Google."""
import base64
import json
from datetime import timedelta

import pytest

from app import booking_models as b
from app.booking_models import BookingRequest
from app.extensions import db
from app.models import User, VendorProfile, WeddingProject
from app.seed import DEMO_PASSWORD, seed_demo
from app.services import bookings as bookings_service
from app.services import vendor_google_calendar as vgcal
from app.utils import today_bd
from app.vendor_google_models import CONNECTED, DECLINED, VendorGoogleEvent, VendorGoogleLink

from .conftest import login, logout

DAY = today_bd() + timedelta(days=61)
OTHER_DAY = today_bd() + timedelta(days=62)


def _id_token(email):
    body = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return f"header.{body}.signature"


class FakeResponse:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data or {}

    def json(self):
        return self._data


class FakeGoogle:
    """Stands in for Google. Remembers every call."""

    def __init__(self):
        self.calls = []
        self.events = {}            # event id -> body
        self.counter = 0

    def __call__(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if url == vgcal.TOKEN_URL:
            if kwargs["data"]["grant_type"] == "authorization_code":
                return FakeResponse(200, {"access_token": "access-1", "refresh_token": "refresh-1",
                                          "expires_in": 3600, "scope": "openid email calendar.app.created",
                                          "id_token": _id_token("vendor@gmail.test")})
            return FakeResponse(200, {"access_token": "access-2", "expires_in": 3600})
        if url == vgcal.REVOKE_URL:
            return FakeResponse(200)
        if url == f"{vgcal.API_ROOT}/calendars" and method == "POST":
            return FakeResponse(200, {"id": "cal-1"})
        if url == f"{vgcal.API_ROOT}/calendars/cal-1" and method == "GET":
            return FakeResponse(200, {"id": "cal-1"})
        if url == f"{vgcal.API_ROOT}/calendars/cal-1" and method == "DELETE":
            return FakeResponse(204)
        if url == f"{vgcal.API_ROOT}/calendars/cal-1/events" and method == "POST":
            self.counter += 1
            event_id = f"evt{self.counter}"
            self.events[event_id] = kwargs["json"]
            return FakeResponse(200, {"id": event_id, "htmlLink": f"https://calendar.example/{event_id}"})
        if url.startswith(f"{vgcal.API_ROOT}/calendars/cal-1/events/"):
            event_id = url.rsplit("/", 1)[1]
            if method == "PUT":
                self.events[event_id] = kwargs["json"]
                return FakeResponse(200, {"id": event_id})
            if method == "DELETE":
                self.events.pop(event_id, None)
                return FakeResponse(204)
        raise AssertionError(f"Unexpected call: {method} {url}")

    def count(self, method, contains=""):
        return len([c for c in self.calls if c[0] == method and contains in c[1]])


@pytest.fixture
def fake(app, monkeypatch):
    app.config.update(GOOGLE_CLIENT_ID="client-id", GOOGLE_CLIENT_SECRET="client-secret")
    fake_google = FakeGoogle()
    monkeypatch.setattr(vgcal, "_send", fake_google)
    return fake_google


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()


@pytest.fixture(autouse=True)
def listener():
    """Make sure the sync listener is registered, as importing the vendor package does."""
    vgcal.register()


def vendor_id(app, email="shapla@ayojon.test"):
    with app.app_context():
        return (VendorProfile.query.join(User, VendorProfile.user_id == User.id)
                .filter(User.email == email).one().id)


def connect_directly(app):
    """Save a connection without going through Google's pages."""
    with app.app_context():
        with app.test_request_context(base_url="http://127.0.0.1:1225"):
            vgcal.connect(vendor_id(app), "code")


def make_booking(app, day=DAY):
    """A pending request from the demo couple to Shapla, made directly in the database."""
    with app.app_context():
        project = (WeddingProject.query.join(User, WeddingProject.user_id == User.id)
                   .filter(User.email == "couple@ayojon.test").one())
        vendor = db.session.get(VendorProfile, vendor_id(app))
        return bookings_service.create_request(project, vendor, day, 100, "", None).id


def run(app, action, booking_id, *args):
    with app.app_context():
        booking = db.session.get(BookingRequest, booking_id)
        getattr(bookings_service, action)(booking, *args)


def event_rows(app):
    with app.app_context():
        return VendorGoogleEvent.query.count()


def as_vendor(client):
    logout(client)
    login(client, "shapla@ayojon.test", DEMO_PASSWORD)


# ----- the pop-up ------------------------------------------------------------------------------------
def test_popup_is_shown_until_the_vendor_answers(app, demo, client, fake):
    as_vendor(client)
    page = client.get("/vendor/calendar")
    assert page.status_code == 200
    assert b"Sync with Google Calendar?" in page.data
    assert b"vendorGoogleModal" in page.data


def test_no_thanks_is_remembered(app, demo, client, fake):
    as_vendor(client)
    client.post("/vendor/calendar/google/decline")
    with app.app_context():
        assert VendorGoogleLink.query.one().choice == DECLINED
    page = client.get("/vendor/calendar")
    assert b"vendorGoogleModal" not in page.data
    assert b"Sync with Google Calendar" in page.data          # the small link stays


def test_couples_cannot_open_the_pages(app, demo, client, fake):
    logout(client)
    login(client, "couple@ayojon.test", DEMO_PASSWORD)
    assert client.get("/vendor/calendar/google").status_code == 403
    assert client.post("/vendor/calendar/google/decline").status_code == 403


# ----- connecting -----------------------------------------------------------------------------------------
def test_yes_sends_the_vendor_to_google(app, demo, client, fake):
    as_vendor(client)
    reply = client.post("/vendor/calendar/google/connect")
    assert reply.status_code == 302
    assert reply.headers["Location"].startswith(vgcal.AUTH_URL)
    assert "calendar.app.created" in reply.headers["Location"]


def test_yes_without_google_keys_explains_and_does_not_crash(app, demo, client, monkeypatch):
    app.config.update(GOOGLE_CLIENT_ID=None, GOOGLE_CLIENT_SECRET=None)
    as_vendor(client)
    reply = client.post("/vendor/calendar/google/connect", follow_redirects=True)
    assert b"not set up" in reply.data


def test_callback_rejects_a_wrong_state(app, demo, client, fake):
    as_vendor(client)
    client.post("/vendor/calendar/google/connect")
    client.get("/vendor/calendar/google/callback?code=abc&state=wrong")
    with app.app_context():
        assert VendorGoogleLink.query.count() == 0


def test_callback_saves_the_connection_and_syncs_accepted_bookings(app, demo, client, fake):
    booking_id = make_booking(app)
    run(app, "accept", booking_id)                      # accepted before the vendor connected
    as_vendor(client)
    location = client.post("/vendor/calendar/google/connect").headers["Location"]
    state = location.split("state=")[1].split("&")[0]
    reply = client.get(f"/vendor/calendar/google/callback?code=abc&state={state}", follow_redirects=True)
    assert b"Google Calendar connected" in reply.data
    assert b"vendor@gmail.test" in reply.data
    with app.app_context():
        link = VendorGoogleLink.query.one()
        assert link.choice == CONNECTED and link.calendar_id == "cal-1"
        assert link.refresh_token != "refresh-1"        # stored encrypted
        assert VendorGoogleEvent.query.count() == 1
    assert fake.count("POST", "/events") == 1
    assert b"Open in Google" in reply.data


def test_the_tokens_are_encrypted_and_readable_again(app):
    with app.app_context():
        assert vgcal.decrypt(vgcal.encrypt("secret")) == "secret"
        assert vgcal.encrypt("secret") != "secret"


# ----- keeping Google up to date ------------------------------------------------------------------------------
def test_accepting_adds_an_all_day_event(app, demo, fake):
    connect_directly(app)
    booking_id = make_booking(app)
    run(app, "accept", booking_id)
    assert event_rows(app) == 1
    (body,) = fake.events.values()
    assert body["start"] == {"date": DAY.isoformat()}
    assert body["end"] == {"date": (DAY + timedelta(days=1)).isoformat()}
    assert body["summary"].startswith("Booked: ")


def test_a_pending_request_is_not_in_google(app, demo, fake):
    connect_directly(app)
    make_booking(app)
    assert event_rows(app) == 0
    assert fake.count("POST", "/events") == 0


def test_a_suggested_date_taken_by_the_couple_is_added_on_the_new_date(app, demo, fake):
    connect_directly(app)
    booking_id = make_booking(app)
    run(app, "propose_alternative", booking_id, OTHER_DAY)
    run(app, "accept_alternative", booking_id)
    assert event_rows(app) == 1
    assert fake.count("POST", "/events") == 1               # nothing was in Google for the old date
    (body,) = fake.events.values()
    assert body["start"] == {"date": OTHER_DAY.isoformat()}


def test_cancelling_removes_the_event(app, demo, fake):
    connect_directly(app)
    booking_id = make_booking(app)
    run(app, "accept", booking_id)
    run(app, "cancel", booking_id, "vendor")
    assert event_rows(app) == 0
    assert fake.events == {}


def test_a_completed_booking_stays_in_google(app, demo, fake):
    connect_directly(app)
    booking_id = make_booking(app)
    run(app, "accept", booking_id)
    with app.app_context():
        booking = db.session.get(BookingRequest, booking_id)
        booking.service_date = today_bd()               # pretend the day has come
        db.session.commit()
    run(app, "complete", booking_id)
    assert event_rows(app) == 1


def test_nothing_happens_for_a_vendor_who_said_no(app, demo, fake):
    with app.app_context():
        vgcal.decline(vendor_id(app))
    booking_id = make_booking(app)
    run(app, "accept", booking_id)
    assert fake.calls == []


def test_a_google_failure_never_breaks_the_booking(app, demo, fake, monkeypatch):
    connect_directly(app)

    def broken(method, url, **kwargs):
        raise vgcal.requests.ConnectionError("no internet")
    monkeypatch.setattr(vgcal, "_send", broken)
    booking_id = make_booking(app)
    run(app, "accept", booking_id)
    with app.app_context():
        assert db.session.get(BookingRequest, booking_id).status == b.ACCEPTED


# ----- turning it off ---------------------------------------------------------------------------------------------
def test_turn_off_forgets_the_tokens_and_does_not_ask_again(app, demo, client, fake):
    connect_directly(app)
    booking_id = make_booking(app)
    run(app, "accept", booking_id)
    as_vendor(client)
    client.post("/vendor/calendar/google/disconnect", data={"remove_calendar": "1"})
    with app.app_context():
        link = VendorGoogleLink.query.one()
        assert link.choice == DECLINED and link.refresh_token is None
        assert VendorGoogleEvent.query.count() == 0
    assert fake.count("DELETE", "/calendars/cal-1") == 1
    assert b"vendorGoogleModal" not in client.get("/vendor/calendar").data


def test_sync_now_adds_missing_bookings(app, demo, client, fake):
    booking_id = make_booking(app)
    run(app, "accept", booking_id)
    connect_directly(app)                                # connected after the booking was accepted
    assert event_rows(app) == 0
    as_vendor(client)
    reply = client.post("/vendor/calendar/google/sync", follow_redirects=True)
    assert b"1 added" in reply.data
    assert event_rows(app) == 1
    again = client.post("/vendor/calendar/google/sync", follow_redirects=True)
    assert b"already up to date" in again.data
