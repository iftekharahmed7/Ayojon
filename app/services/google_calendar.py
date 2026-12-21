"""Module 3, member 2: Calendar Sync & Reminders - talking to Google Calendar.

How it works
1. The couple presses "Connect Google Calendar". Google asks them to allow Ayojon to make one
   calendar of its own ("Ayojon wedding") and manage the events in it. Ayojon cannot see the
   couple's other calendars (scope calendar.app.created).
2. Ayojon keeps the refresh token (encrypted with the SECRET_KEY) to update the calendar later.
3. sync_user() works out every event the calendar should have (desired_events) and compares it
   with what it put there before (CalendarEventLink): new events are added, changed ones updated,
   and events whose source is gone (a deleted function, a cancelled booking, a ticked task) removed.
4. app/services/calendar_watch.py runs sync_user() by itself after a wedding function, checklist
   task, booking or payment changes.

Set-up: Google Cloud console > APIs & Services > enable "Google Calendar API" > Credentials >
OAuth client ID (Web application), with this redirect URI:
    http://127.0.0.1:<port>/couple/calendar/callback
Then put GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env. While the app is in "Testing" mode
on the consent screen, add each Google account that will connect as a test user.
"""
import base64
import hashlib
import json
import logging
from datetime import datetime, timedelta
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, has_request_context, url_for

from .. import booking_models as b
from ..booking_models import BookingRequest
from ..calendar_models import CalendarConnection, CalendarEventLink
from ..extensions import db
from ..models import Booking, Ceremony, ChecklistTask, User, utcnow
from ..utils import format_bdt, today_bd
from .due_dates import balance_due_date, deposit_due_date

log = logging.getLogger("ayojon.calendar")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API_ROOT = "https://www.googleapis.com/calendar/v3"
SCOPES = "openid email https://www.googleapis.com/auth/calendar.app.created"
CALENDAR_NAME = "Ayojon wedding"
TIME_ZONE = "Asia/Dhaka"
TIMEOUT = 15
FUNCTION_HOURS = 3          # a wedding function with a start time is shown as 3 hours long

DAY = 24 * 60               # reminder times are in minutes before the event
WEEK = 7 * DAY


class CalendarError(Exception):
    """`message` is safe to show. `disconnected` = the couple must connect again."""

    def __init__(self, message, disconnected=False):
        super().__init__(message)
        self.message = message
        self.disconnected = disconnected


# ----- settings and tokens -------------------------------------------------------------
def is_configured():
    config = current_app.config
    return bool(config.get("GOOGLE_CLIENT_ID") and config.get("GOOGLE_CLIENT_SECRET"))


def redirect_uri():
    return current_app.config.get("GOOGLE_REDIRECT_URI") or url_for("couple.calendar_callback", _external=True)


def _fernet():
    key = hashlib.sha256(("ayojon-calendar:" + current_app.config["SECRET_KEY"]).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode()


def decrypt(text):
    try:
        return _fernet().decrypt(text.encode()).decode()
    except (InvalidToken, AttributeError, ValueError):
        raise CalendarError("Your Google connection has expired. Please connect again.", disconnected=True) from None


# ----- HTTP (tests replace _send) --------------------------------------------------------
def _send(method, url, **kwargs):
    return requests.request(method, url, timeout=TIMEOUT, **kwargs)


def _call(method, url, token=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = _send(method, url, headers=headers, **kwargs)
    except requests.RequestException as exc:
        log.warning("Google could not be reached: %s", type(exc).__name__)
        raise CalendarError("Google Calendar could not be reached. Please try again later.") from None
    return response


def _json(response):
    try:
        return response.json()
    except ValueError:
        return {}


# ----- connecting -----------------------------------------------------------------------
def auth_url(state):
    params = {
        "client_id": current_app.config["GOOGLE_CLIENT_ID"], "redirect_uri": redirect_uri(),
        "response_type": "code", "scope": SCOPES, "access_type": "offline", "prompt": "consent",
        "include_granted_scopes": "true", "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _email_from_id_token(id_token):
    """The Google address, read from the id_token Google just sent us (shown on the page only)."""
    try:
        payload = id_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return str(json.loads(base64.urlsafe_b64decode(payload)).get("email", ""))[:255]
    except (IndexError, ValueError, AttributeError):
        return ""


def connect(user, code):
    """Swap the code from Google for tokens and save the connection. Returns the connection."""
    response = _call("POST", TOKEN_URL, data={
        "code": code, "client_id": current_app.config["GOOGLE_CLIENT_ID"],
        "client_secret": current_app.config["GOOGLE_CLIENT_SECRET"],
        "redirect_uri": redirect_uri(), "grant_type": "authorization_code",
    })
    data = _json(response)
    if response.status_code != 200 or not data.get("access_token"):
        log.warning("Google token exchange failed: %s %s", response.status_code, data.get("error"))
        raise CalendarError("Google did not accept the connection. Please try again.")
    if "calendar.app.created" not in data.get("scope", "calendar.app.created"):
        raise CalendarError("Please tick the box that lets Ayojon manage its calendar, then try again.")

    conn = CalendarConnection.query.filter_by(user_id=user.id).first()
    refresh = data.get("refresh_token")
    if conn is None:
        if not refresh:
            raise CalendarError("Google did not send a refresh token. Please try connecting again.")
        conn = CalendarConnection(user_id=user.id, refresh_token=encrypt(refresh))
        db.session.add(conn)
    elif refresh:
        conn.refresh_token = encrypt(refresh)
    conn.access_token = encrypt(data["access_token"])
    conn.token_expires_at = utcnow() + timedelta(seconds=int(data.get("expires_in", 3600)))
    conn.google_email = _email_from_id_token(data.get("id_token", "")) or conn.google_email
    conn.last_error = ""
    db.session.commit()
    return conn


def access_token(conn):
    """A working access token, refreshed when it is about to run out."""
    if conn.access_token and conn.token_expires_at and conn.token_expires_at > utcnow() + timedelta(seconds=60):
        return decrypt(conn.access_token)
    response = _call("POST", TOKEN_URL, data={
        "client_id": current_app.config["GOOGLE_CLIENT_ID"],
        "client_secret": current_app.config["GOOGLE_CLIENT_SECRET"],
        "refresh_token": decrypt(conn.refresh_token), "grant_type": "refresh_token",
    })
    data = _json(response)
    if response.status_code != 200 or not data.get("access_token"):
        if data.get("error") == "invalid_grant":          # the couple removed Ayojon's access in Google
            raise CalendarError("Google access was removed. Please connect your calendar again.", disconnected=True)
        raise CalendarError("Google Calendar is not answering right now. Please try again later.")
    conn.access_token = encrypt(data["access_token"])
    conn.token_expires_at = utcnow() + timedelta(seconds=int(data.get("expires_in", 3600)))
    return data["access_token"]


def disconnect(conn, remove_calendar=True):
    """Forget the connection. Optionally delete the Ayojon calendar (and its events) first."""
    try:
        token = access_token(conn)
        if remove_calendar and conn.calendar_id:
            _call("DELETE", f"{API_ROOT}/calendars/{conn.calendar_id}", token=token)
        _call("POST", REVOKE_URL, data={"token": decrypt(conn.refresh_token)})
    except CalendarError:
        pass                                   # still forget it on our side
    db.session.delete(conn)
    db.session.commit()


# ----- what the calendar should show -------------------------------------------------------
def _link(endpoint, **values):
    return url_for(endpoint, _external=True, **values)


def _all_day(day, summary, description, reminders):
    return {"summary": summary, "description": description,
            "start": {"date": day.isoformat()}, "end": {"date": (day + timedelta(days=1)).isoformat()},
            "reminders": {"useDefault": False, "overrides": reminders}}


def _popup(*minutes, email=None):
    rows = [{"method": "popup", "minutes": m} for m in minutes]
    if email is not None:
        rows.append({"method": "email", "minutes": email})
    return rows


def desired_events(user):
    """{source_key: Google event body} for everything Ayojon puts in this couple's calendar."""
    project = user.project
    if project is None:
        return {}
    events = {}
    events["wedding"] = _all_day(
        project.wedding_date, f"Our wedding: {project.title}",
        f"{project.city}. Planned in Ayojon: {_link('couple.dashboard')}", _popup(WEEK, DAY, email=WEEK))

    for ceremony in Ceremony.query.filter_by(project_id=project.id).all():
        description = "\n".join(part for part in [ceremony.notes, f"Timeline: {_link('couple.timeline')}"] if part)
        if ceremony.time is not None:
            start = datetime.combine(ceremony.date, ceremony.time)
            body = {"summary": ceremony.name, "description": description, "location": ceremony.venue,
                    "start": {"dateTime": start.isoformat(timespec="minutes") + ":00", "timeZone": TIME_ZONE},
                    "end": {"dateTime": (start + timedelta(hours=FUNCTION_HOURS)).isoformat(timespec="minutes") + ":00",
                            "timeZone": TIME_ZONE},
                    "reminders": {"useDefault": False, "overrides": _popup(DAY, 120)}}
        else:
            body = _all_day(ceremony.date, ceremony.name, description, _popup(DAY))
            body["location"] = ceremony.venue
        events[f"ceremony:{ceremony.id}"] = body

    for booking in BookingRequest.query.filter(BookingRequest.project_id == project.id,
                                               BookingRequest.status.in_(b.HOLDS_DATE)).all():
        vendor = booking.vendor
        details = [f"{vendor.category.name} booked through Ayojon.",
                   booking.package_name and f"Package: {booking.package_name}",
                   f"Guests: {booking.guest_count}", f"Phone: {vendor.contact_phone}",
                   f"Bookings: {_link('couple.bookings')}"]
        events[f"booking:{booking.id}"] = _all_day(
            booking.service_date, f"{vendor.category.name}: {vendor.business_name}",
            "\n".join(line for line in details if line), _popup(DAY))

    financial = (Booking.query.join(BookingRequest, Booking.booking_request_id == BookingRequest.id)
                 .filter(Booking.project_id == project.id, BookingRequest.status == b.ACCEPTED,
                         Booking.status.in_(("pending_deposit", "confirmed"))).all())
    for booking in financial:
        name = booking.vendor.business_name
        checkout = _link("couple.checkout", booking_id=booking.id)
        if booking.status == "pending_deposit":
            accepted = booking.booking_request.decided_at
            due = deposit_due_date(booking, accepted.date() if accepted else today_bd())
            events[f"deposit:{booking.id}"] = _all_day(
                due, f"Pay deposit: {name} ({format_bdt(booking.deposit_amount)})",
                f"Pay the booking deposit to confirm {name}: {checkout}", _popup(DAY, email=DAY))
        else:
            remaining = booking.agreed_amount - booking.deposit_amount
            if remaining > 0:
                events[f"balance:{booking.id}"] = _all_day(
                    balance_due_date(booking), f"Pay the rest: {name} ({format_bdt(remaining)})",
                    f"Remaining payment for {name}. Booking: {checkout}", _popup(DAY))

    for task in ChecklistTask.query.filter(ChecklistTask.project_id == project.id, ChecklistTask.is_done.is_(False),
                                           ChecklistTask.due_date.isnot(None)).all():
        events[f"task:{task.id}"] = _all_day(task.due_date, f"Checklist: {task.title}",
                                             f"Checklist: {_link('couple.checklist')}", _popup(DAY))
    return events


def fingerprint(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32]


# ----- syncing ---------------------------------------------------------------------------------
def _ensure_calendar(conn, token):
    if conn.calendar_id:
        response = _call("GET", f"{API_ROOT}/calendars/{conn.calendar_id}", token=token)
        if response.status_code == 200:
            return
        if response.status_code not in (404, 410):
            raise CalendarError("Google Calendar is not answering right now. Please try again later.")
        CalendarEventLink.query.filter_by(connection_id=conn.id).delete()     # the couple deleted it
    response = _call("POST", f"{API_ROOT}/calendars", token=token,
                     json={"summary": CALENDAR_NAME, "timeZone": TIME_ZONE,
                           "description": "Your wedding plan from Ayojon. Ayojon keeps this calendar up to date."})
    data = _json(response)
    if response.status_code not in (200, 201) or not data.get("id"):
        raise CalendarError("Ayojon could not create its calendar in your Google account.")
    conn.calendar_id = data["id"]


def _events_url(conn, event_id=None):
    url = f"{API_ROOT}/calendars/{conn.calendar_id}/events"
    return f"{url}/{event_id}" if event_id else url


def sync_user(user_id):
    """Bring the couple's Ayojon calendar up to date. Returns {"added", "updated", "removed"}."""
    conn = CalendarConnection.query.filter_by(user_id=user_id).first()
    user = db.session.get(User, user_id)
    if conn is None or user is None or not is_configured():
        return None
    counts = {"added": 0, "updated": 0, "removed": 0}
    try:
        token = access_token(conn)
        _ensure_calendar(conn, token)
        desired = desired_events(user)
        links = {link.source_key: link for link in conn.events}

        for key, body in desired.items():
            stamp = fingerprint(body)
            link = links.get(key)
            if link is not None and link.fingerprint == stamp:
                continue
            if link is not None:
                response = _call("PUT", _events_url(conn, link.google_event_id), token=token, json=body)
                if response.status_code == 200:
                    link.fingerprint = stamp
                    counts["updated"] += 1
                    continue
                if response.status_code not in (404, 410):          # deleted in Google: add it again below
                    raise CalendarError("Google Calendar did not accept an update.")
            response = _call("POST", _events_url(conn), token=token, json=body)
            data = _json(response)
            if response.status_code not in (200, 201) or not data.get("id"):
                raise CalendarError("Google Calendar did not accept a new event.")
            if link is None:
                db.session.add(CalendarEventLink(connection=conn, source_key=key, google_event_id=data["id"],
                                                 fingerprint=stamp))
            else:
                link.google_event_id, link.fingerprint = data["id"], stamp
            counts["added"] += 1

        for key, link in links.items():
            if key in desired:
                continue
            response = _call("DELETE", _events_url(conn, link.google_event_id), token=token)
            if response.status_code not in (200, 204, 404, 410):
                raise CalendarError("Google Calendar did not remove an old event.")
            db.session.delete(link)
            counts["removed"] += 1

        conn.last_synced_at, conn.last_error = utcnow(), ""
        db.session.commit()
        return counts
    except CalendarError as exc:
        db.session.rollback()
        conn = CalendarConnection.query.filter_by(user_id=user_id).first()
        if conn is not None:
            conn.last_error = exc.message[:255]
            db.session.commit()
        raise


def sync_user_quietly(user_id):
    """sync_user() for background jobs: needs a request context for links, never raises."""
    def run():
        try:
            sync_user(user_id)
        except CalendarError as exc:
            log.info("Calendar sync for user %s: %s", user_id, exc.message)
    if has_request_context():
        run()
    else:
        with current_app.test_request_context(base_url=current_app.config["SITE_URL"]):
            run()
