"""Module 3, member 2: Calendar Sync & Reminders. Google is replaced by FakeGoogle."""
import base64
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from app.calendar_models import CalendarConnection, CalendarEventLink
from app.extensions import db
from app.models import Ceremony, ChecklistTask, User, WeddingProject
from app.seed import DEMO_PASSWORD, seed_demo
from app.services import google_calendar as gcal

from .conftest import login


class FakeResponse:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data or {}

    def json(self):
        return self._data


class FakeGoogle:
    """Remembers the events of one Ayojon calendar, like Google would."""

    def __init__(self):
        self.calendars, self.events, self.calls, self.next_id = {}, {}, [], 1

    def __call__(self, method, url, headers=None, data=None, json=None):
        self.calls.append((method, url))
        if url == gcal.TOKEN_URL:
            if data["grant_type"] == "authorization_code" and data["code"] != "good-code":
                return FakeResponse(400, {"error": "invalid_grant"})
            payload = base64.urlsafe_b64encode(b'{"email": "nusrat@gmail.com"}').decode().rstrip("=")
            return FakeResponse(200, {"access_token": "token", "refresh_token": "refresh", "expires_in": 3600,
                                      "scope": gcal.SCOPES, "id_token": f"x.{payload}.y"})
        if url == gcal.REVOKE_URL:
            return FakeResponse(200)
        path = url.replace(gcal.API_ROOT, "")
        if method == "POST" and path == "/calendars":
            self.calendars["cal1"] = json
            return FakeResponse(200, {"id": "cal1"})
        if path.startswith("/calendars/cal1/events"):
            event_id = path.split("/events")[1].strip("/")
            if method == "POST":
                event_id = f"ev{self.next_id}"
                self.next_id += 1
                self.events[event_id] = json
                return FakeResponse(200, {"id": event_id})
            if event_id not in self.events:
                return FakeResponse(404)
            if method == "PUT":
                self.events[event_id] = json
                return FakeResponse(200, {"id": event_id})
            if method == "DELETE":
                del self.events[event_id]
                return FakeResponse(204)
        if path == "/calendars/cal1":
            if method == "DELETE":
                self.calendars.pop("cal1", None)
                self.events.clear()
                return FakeResponse(204)
            return FakeResponse(200 if "cal1" in self.calendars else 404, {"id": "cal1"})
        return FakeResponse(404)

    def titles(self):
        return sorted(event["summary"] for event in self.events.values())


@pytest.fixture
def google(app, monkeypatch):
    app.config.update(GOOGLE_CLIENT_ID="client-id", GOOGLE_CLIENT_SECRET="client-secret")
    fake = FakeGoogle()
    monkeypatch.setattr(gcal, "_send", fake)
    return fake


@pytest.fixture
def couple(app, client):
    with app.app_context():
        seed_demo()
        project = WeddingProject.query.join(User).filter(User.email == "couple@ayojon.test").one()
        project.tasks[:] = project.tasks[:2]                   # keep the test calendar small
        for task in project.tasks:
            task.is_done = False
        db.session.commit()
    login(client, "couple@ayojon.test", DEMO_PASSWORD)
    return client


def connect(client):
    response = client.get("/couple/calendar/connect")
    assert response.location.startswith(gcal.AUTH_URL)
    params = parse_qs(urlparse(response.location).query)
    assert params["scope"] == [gcal.SCOPES] and params["access_type"] == ["offline"]
    return client.get(f"/couple/calendar/callback?state={params['state'][0]}&code=good-code", follow_redirects=True)


def test_page_explains_when_google_is_not_set_up(app, couple):
    html = couple.get("/couple/calendar").get_data(as_text=True)
    assert "not set up on this site yet" in html and "Our wedding" in html          # the preview still works


def test_connecting_creates_the_calendar_and_events(app, couple, google):
    html = connect(couple).get_data(as_text=True)
    assert "Google Calendar connected" in html and "nusrat@gmail.com" in html
    assert google.calendars["cal1"]["summary"] == "Ayojon wedding"
    titles = google.titles()
    assert any(title.startswith("Our wedding") for title in titles)
    assert "Main Ceremony" in titles and "Gaye Holud" in titles
    assert sum(title.startswith("Checklist:") for title in titles) == 2
    main = next(event for event in google.events.values() if event["summary"] == "Main Ceremony")
    assert main["start"]["timeZone"] == "Asia/Dhaka" and main["reminders"]["overrides"]
    with app.app_context():
        conn = CalendarConnection.query.one()
        assert conn.refresh_token != "refresh" and gcal.decrypt(conn.refresh_token) == "refresh"   # stored encrypted


def test_changes_are_synced_by_themselves(app, couple, google):
    connect(couple)
    with app.app_context():
        project = WeddingProject.query.join(User).filter(User.email == "couple@ayojon.test").one()
        holud = Ceremony.query.filter_by(project_id=project.id, name="Gaye Holud").one()
        holud.date = holud.date - timedelta(days=1)
        task = ChecklistTask.query.filter_by(project_id=project.id).first()
        task.is_done = True
        db.session.commit()
        new_day = holud.date.isoformat()
    holud_event = next(event for event in google.events.values() if event["summary"] == "Gaye Holud")
    assert holud_event["start"]["dateTime"].startswith(new_day)
    assert sum(title.startswith("Checklist:") for title in google.titles()) == 1        # the done task is removed


def test_sync_now_is_quiet_when_nothing_changed(app, couple, google):
    connect(couple)
    calls = len(google.calls)
    html = couple.post("/couple/calendar/sync", follow_redirects=True).get_data(as_text=True)
    assert "already up to date" in html
    assert all(method == "GET" for method, _url in google.calls[calls:])                   # no event writes


def test_an_event_deleted_in_google_is_added_again(app, couple, google):
    connect(couple)
    event_id = next(key for key, event in google.events.items() if event["summary"] == "Main Ceremony")
    del google.events[event_id]
    with app.app_context():
        link = CalendarEventLink.query.filter_by(google_event_id=event_id).one()
        link.fingerprint = "changed"
        db.session.commit()
    couple.post("/couple/calendar/sync")
    assert "Main Ceremony" in google.titles()


def test_wrong_state_is_refused(app, couple, google):
    couple.get("/couple/calendar/connect")
    html = couple.get("/couple/calendar/callback?state=forged&code=good-code", follow_redirects=True).get_data(as_text=True)
    assert "did not come from this page" in html
    with app.app_context():
        assert CalendarConnection.query.count() == 0


def test_disconnect_removes_the_calendar(app, couple, google):
    connect(couple)
    couple.post("/couple/calendar/disconnect", data={"remove_calendar": "1"})
    assert google.calendars == {} and google.events == {}
    with app.app_context():
        assert CalendarConnection.query.count() == 0 and CalendarEventLink.query.count() == 0


def test_payment_due_dates_follow_the_rule(app):
    class Fake:
        wedding_date = date(2027, 3, 10)
    assert gcal.deposit_due_date(Fake, date(2027, 1, 1)) == date(2027, 1, 8)
    assert gcal.deposit_due_date(Fake, date(2027, 3, 8)) == date(2027, 3, 9)        # never after the day before
    assert gcal.balance_due_date(Fake) == date(2027, 3, 9)
