"""Vendor Google Calendar sync (add-on for Module 3, feature 4): talking to Google.

How it works
1. A vendor who has not decided yet sees a pop-up on the Availability calendar page:
   "Sync your bookings with Google Calendar?"  Yes or No thanks.
2. Yes: Google asks them to allow Ayojon to make one calendar of its own ("Ayojon bookings") and
   manage the events in it. Ayojon cannot see the vendor's other calendars (scope
   calendar.app.created). The refresh token is kept encrypted with the SECRET_KEY.
3. sync_vendor() works out which bookings belong in that calendar (accepted and completed ones),
   compares that with what it put there before (VendorGoogleEvent), and adds, changes or removes
   events to match.
4. register() makes this run by itself, in the background, whenever a booking changes status
   (it listens to on_status_change in app/services/bookings.py). It does nothing for vendors who
   did not connect.

It uses the same GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET as the couples' calendar sync
(app/services/google_calendar.py) but its own redirect address:
    http://127.0.0.1:<port>/vendor/calendar/google/callback
Add that address to the same OAuth client in the Google Cloud console. While the consent screen
is in "Testing" mode, add each vendor's Google account as a test user.
"""
import base64
import hashlib
import json
import logging
from datetime import timedelta
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, has_request_context, url_for

from .. import booking_models as b
from ..booking_models import BookingRequest
from ..extensions import db
from ..models import utcnow
from ..utils import format_bdt, today_bd
from ..vendor_google_models import CONNECTED, DECLINED, VendorGoogleEvent, VendorGoogleLink
from .background import run_jobs
from .bookings import on_status_change

log = logging.getLogger("ayojon.vendor_calendar")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API_ROOT = "https://www.googleapis.com/calendar/v3"
SCOPES = "openid email https://www.googleapis.com/auth/calendar.app.created"
CALENDAR_NAME = "Ayojon bookings"
TIME_ZONE = "Asia/Dhaka"
TIMEOUT = 15
MAX_EVENTS = 500
PAST_DAYS = 30                          # accepted bookings older than this are not added to Google
WEEK, DAY = 7 * 24 * 60, 24 * 60        # reminder times, in minutes before the event


class VendorCalendarError(Exception):
    """`message` is safe to show. `disconnected` = the vendor must connect again."""

    def __init__(self, message, disconnected=False):
        super().__init__(message)
        self.message = message
        self.disconnected = disconnected


# ----- settings, tokens ---------------------------------------------------------------------
def is_configured():
    config = current_app.config
    return bool(config.get("GOOGLE_CLIENT_ID") and config.get("GOOGLE_CLIENT_SECRET"))


def redirect_uri():
    return url_for("vendor.calendar_google_callback", _external=True)


def _fernet():
    key = hashlib.sha256(("ayojon-vendor-calendar:" + current_app.config["SECRET_KEY"]).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode()


def decrypt(text):
    try:
        return _fernet().decrypt(text.encode()).decode()
    except (InvalidToken, AttributeError, ValueError):
        raise VendorCalendarError("Your Google connection has expired. Please connect again.",
                                  disconnected=True) from None


# ----- HTTP (tests replace _send) -------------------------------------------------------------
def _send(method, url, **kwargs):
    return requests.request(method, url, timeout=TIMEOUT, **kwargs)


def _call(method, url, token=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        return _send(method, url, headers=headers, **kwargs)
    except requests.RequestException as exc:
        log.warning("Google could not be reached: %s", type(exc).__name__)
        raise VendorCalendarError("Google Calendar could not be reached. Please try again later.") from None


def _json(response):
    try:
        return response.json()
    except ValueError:
        return {}


# ----- the vendor's answer ---------------------------------------------------------------------
def link_of(vendor_id):
    return VendorGoogleLink.query.filter_by(vendor_id=vendor_id).first()


def decline(vendor_id):
    """"No thanks": remember it, so the pop-up is not shown again."""
    link = link_of(vendor_id)
    if link is None:
        link = VendorGoogleLink(vendor_id=vendor_id, choice=DECLINED)
        db.session.add(link)
    elif not link.is_connected:
        link.choice = DECLINED
    db.session.commit()
    return link


# ----- connecting --------------------------------------------------------------------------------
def auth_url(state):
    params = {
        "client_id": current_app.config["GOOGLE_CLIENT_ID"], "redirect_uri": redirect_uri(),
        "response_type": "code", "scope": SCOPES, "access_type": "offline", "prompt": "consent",
        "include_granted_scopes": "true", "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _email_from_id_token(id_token):
    """The Google address, read from the id_token Google just sent (shown on the page only)."""
    try:
        payload = id_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return str(json.loads(base64.urlsafe_b64decode(payload)).get("email", ""))[:255]
    except (IndexError, ValueError, AttributeError):
        return ""


def connect(vendor_id, code):
    """Swap the code from Google for tokens and save the vendor's "yes". Returns the link."""
    response = _call("POST", TOKEN_URL, data={
        "code": code, "client_id": current_app.config["GOOGLE_CLIENT_ID"],
        "client_secret": current_app.config["GOOGLE_CLIENT_SECRET"],
        "redirect_uri": redirect_uri(), "grant_type": "authorization_code",
    })
    data = _json(response)
    if response.status_code != 200 or not data.get("access_token"):
        log.warning("Google token exchange failed: %s %s", response.status_code, data.get("error"))
        raise VendorCalendarError("Google did not accept the connection. Please try again.")
    if "calendar.app.created" not in data.get("scope", "calendar.app.created"):
        raise VendorCalendarError("Please tick the box that lets Ayojon manage its calendar, then try again.")

    link = link_of(vendor_id)
    refresh = data.get("refresh_token")
    if (link is None or not link.refresh_token) and not refresh:
        raise VendorCalendarError("Google did not send a refresh token. Please try connecting again.")
    if link is None:
        link = VendorGoogleLink(vendor_id=vendor_id, choice=CONNECTED)
        db.session.add(link)
    link.choice = CONNECTED
    if refresh:
        link.refresh_token = encrypt(refresh)
    link.access_token = encrypt(data["access_token"])
    link.token_expires_at = utcnow() + timedelta(seconds=int(data.get("expires_in", 3600)))
    link.google_email = _email_from_id_token(data.get("id_token", "")) or link.google_email
    link.decided_at = utcnow()
    link.last_error = ""
    db.session.commit()
    return link


def access_token(link):
    """A working access token, refreshed when it is about to run out."""
    if link.access_token and link.token_expires_at and link.token_expires_at > utcnow() + timedelta(seconds=60):
        return decrypt(link.access_token)
    response = _call("POST", TOKEN_URL, data={
        "client_id": current_app.config["GOOGLE_CLIENT_ID"],
        "client_secret": current_app.config["GOOGLE_CLIENT_SECRET"],
        "refresh_token": decrypt(link.refresh_token), "grant_type": "refresh_token",
    })
    data = _json(response)
    if response.status_code != 200 or not data.get("access_token"):
        if data.get("error") == "invalid_grant":        # the vendor removed Ayojon's access in Google
            raise VendorCalendarError("Google access was removed. Please connect your calendar again.",
                                      disconnected=True)
        raise VendorCalendarError("Google Calendar is not answering right now. Please try again later.")
    link.access_token = encrypt(data["access_token"])
    link.token_expires_at = utcnow() + timedelta(seconds=int(data.get("expires_in", 3600)))
    return data["access_token"]


def disconnect(link, remove_calendar=False):
    """Turn sync off. Optionally delete the Ayojon calendar (and its events) in Google first.

    The vendor's choice becomes "declined", so the pop-up does not come back."""
    if link.is_connected:
        try:
            token = access_token(link)
            if remove_calendar and link.calendar_id:
                _call("DELETE", f"{API_ROOT}/calendars/{link.calendar_id}", token=token)
            _call("POST", REVOKE_URL, data={"token": decrypt(link.refresh_token)})
        except VendorCalendarError:
            pass                                        # still forget it on our side
    VendorGoogleEvent.query.filter_by(link_id=link.id).delete()
    link.choice = DECLINED
    link.refresh_token = link.access_token = link.token_expires_at = link.calendar_id = None
    link.google_email = ""
    link.last_error = ""
    link.decided_at = utcnow()
    db.session.commit()


# ----- what the calendar should show --------------------------------------------------------------
def _link(endpoint, **values):
    return url_for(endpoint, _external=True, **values)


def desired_events(vendor_id, keep_ids=()):
    """{booking id: Google event body} for the vendor's bookings.

    Accepted bookings from the last 30 days onwards are included. A booking that is already in
    Google (keep_ids) stays there after it is completed, so the calendar keeps its history.
    Old demo or past bookings that were never in Google are not added."""
    oldest = today_bd() - timedelta(days=PAST_DAYS)
    rows = (BookingRequest.query
            .filter(BookingRequest.vendor_id == vendor_id, BookingRequest.status.in_(b.HOLDS_DATE))
            .order_by(BookingRequest.service_date, BookingRequest.id).limit(MAX_EVENTS).all())
    events = {}
    for booking in rows:
        if booking.id not in keep_ids and (booking.status != b.ACCEPTED or booking.service_date < oldest):
            continue
        couple = booking.project.owner.name if booking.project and booking.project.owner else "A couple"
        lines = [booking.package_name and f"Package: {booking.package_name}",
                 f"Guests: {booking.guest_count}",
                 booking.estimated_cost is not None and f"Estimated cost: {format_bdt(booking.estimated_cost)}",
                 f"Status: {booking.status_label}",
                 booking.message and f"Message from the couple: {booking.message[:300]}",
                 f"Manage in Ayojon: {_link('vendor.booking_requests')}"]
        day = booking.service_date
        events[booking.id] = {
            "summary": f"Booked: {couple}",
            "description": "\n".join(line for line in lines if line),
            "start": {"date": day.isoformat()},
            "end": {"date": (day + timedelta(days=1)).isoformat()},     # all-day events end the next day
            "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": WEEK},
                                                             {"method": "popup", "minutes": DAY}]},
        }
    return events


def fingerprint(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32]


# ----- syncing ---------------------------------------------------------------------------------------
def _ensure_calendar(link, token):
    if link.calendar_id:
        response = _call("GET", f"{API_ROOT}/calendars/{link.calendar_id}", token=token)
        if response.status_code == 200:
            return
        if response.status_code not in (404, 410):
            raise VendorCalendarError("Google Calendar is not answering right now. Please try again later.")
        VendorGoogleEvent.query.filter_by(link_id=link.id).delete()        # the vendor deleted it
    response = _call("POST", f"{API_ROOT}/calendars", token=token,
                     json={"summary": CALENDAR_NAME, "timeZone": TIME_ZONE,
                           "description": "Your accepted bookings from Ayojon. Ayojon keeps this calendar up to date."})
    data = _json(response)
    if response.status_code not in (200, 201) or not data.get("id"):
        raise VendorCalendarError("Ayojon could not create its calendar in your Google account.")
    link.calendar_id = data["id"]


def _events_url(link, event_id=None):
    url = f"{API_ROOT}/calendars/{link.calendar_id}/events"
    return f"{url}/{event_id}" if event_id else url


def sync_vendor(vendor_id):
    """Bring the vendor's "Ayojon bookings" calendar up to date.

    Returns {"added", "updated", "removed"}, or None when the vendor has not connected."""
    link = link_of(vendor_id)
    if link is None or not link.is_connected or not is_configured():
        return None
    counts = {"added": 0, "updated": 0, "removed": 0}
    try:
        token = access_token(link)
        _ensure_calendar(link, token)
        known = {row.booking_id: row for row in link.events}
        desired = desired_events(vendor_id, keep_ids=set(known))

        for booking_id, body in desired.items():
            stamp = fingerprint(body)
            row = known.get(booking_id)
            if row is not None and row.fingerprint == stamp:
                continue
            if row is not None:
                response = _call("PUT", _events_url(link, row.google_event_id), token=token, json=body)
                if response.status_code == 200:
                    row.fingerprint = stamp
                    counts["updated"] += 1
                    continue
                if response.status_code not in (404, 410):          # deleted in Google: add it again below
                    raise VendorCalendarError("Google Calendar did not accept an update.")
            response = _call("POST", _events_url(link), token=token, json=body)
            data = _json(response)
            if response.status_code not in (200, 201) or not data.get("id"):
                raise VendorCalendarError("Google Calendar did not accept a new event.")
            if row is None:
                db.session.add(VendorGoogleEvent(link=link, booking_id=booking_id, google_event_id=data["id"],
                                                 html_link=(data.get("htmlLink") or "")[:500], fingerprint=stamp))
            else:
                row.google_event_id, row.fingerprint = data["id"], stamp
                row.html_link = (data.get("htmlLink") or "")[:500]
            counts["added"] += 1

        for booking_id, row in known.items():
            if booking_id in desired:
                continue
            response = _call("DELETE", _events_url(link, row.google_event_id), token=token)
            if response.status_code not in (200, 204, 404, 410):
                raise VendorCalendarError("Google Calendar did not remove an old event.")
            db.session.delete(row)
            counts["removed"] += 1

        link.last_synced_at, link.last_error = utcnow(), ""
        db.session.commit()
        return counts
    except VendorCalendarError as exc:
        db.session.rollback()
        link = link_of(vendor_id)
        if link is not None:
            link.last_error = exc.message[:255]
            db.session.commit()
        raise


def sync_vendor_quietly(vendor_id):
    """sync_vendor() for background jobs: builds its own request context for links, never raises."""
    def run():
        try:
            sync_vendor(vendor_id)
        except VendorCalendarError as exc:
            log.info("Vendor calendar sync for vendor %s: %s", vendor_id, exc.message)
            if exc.disconnected:
                link = link_of(vendor_id)
                if link is not None and link.is_connected:
                    disconnect(link)
    if has_request_context():
        run()
    else:
        with current_app.test_request_context(base_url=current_app.config["SITE_URL"]):
            run()


# ----- the listener (runs by itself when a booking changes) ----------------------------------------------
def booking_changed(booking, old_status, new_status, actor):
    """Listener for app/services/bookings.py. Runs after the booking change is saved."""
    if not is_configured():
        return
    link = link_of(booking.vendor_id)
    if link is None or not link.is_connected:
        return
    run_jobs(current_app._get_current_object(), [(sync_vendor_quietly, (booking.vendor_id,))])


def register():
    on_status_change(booking_changed)


# ----- numbers for the pages ------------------------------------------------------------------------------
def upcoming_unsynced(vendor_id):
    """How many upcoming accepted bookings are not in Google yet."""
    link = link_of(vendor_id)
    if link is None or not link.is_connected:
        return 0
    done = {row.booking_id for row in link.events}
    rows = BookingRequest.query.filter(
        BookingRequest.vendor_id == vendor_id, BookingRequest.status == b.ACCEPTED,
        BookingRequest.service_date >= today_bd()).all()
    return sum(1 for booking in rows if booking.id not in done)


def synced_rows(link):
    """The synced bookings, soonest first, for the status page."""
    rows = (VendorGoogleEvent.query.join(BookingRequest, VendorGoogleEvent.booking_id == BookingRequest.id)
            .filter(VendorGoogleEvent.link_id == link.id)
            .order_by(BookingRequest.service_date, BookingRequest.id).all())
    return rows
