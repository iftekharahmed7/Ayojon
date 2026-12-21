"""Module 3, member 2: Calendar Sync & Reminders - the couple's page.

/couple/calendar             status, what will be in the calendar, connect / sync / disconnect
/couple/calendar/connect     send the couple to Google to allow access
/couple/calendar/callback    Google sends them back here with a code
/couple/calendar/sync        sync now (POST)
/couple/calendar/disconnect  forget the connection (POST)
The Google part is in app/services/google_calendar.py.
"""
import secrets

from flask import flash, redirect, render_template, request, session, url_for
from flask_login import current_user

from ..calendar_models import CalendarConnection
from ..services import google_calendar as gcal
from ..services.due_dates import DEPOSIT_DUE_DAYS
from . import bp

STATE_KEY = "google_calendar_state"


def _connection():
    return CalendarConnection.query.filter_by(user_id=current_user.id).first()


def _preview():
    """What the calendar will show, as (date text, title) rows sorted by date."""
    rows = []
    for key, body in gcal.desired_events(current_user).items():
        start = body["start"].get("date") or body["start"].get("dateTime", "")[:10]
        rows.append((start, body["summary"], key.split(":")[0]))
    return sorted(rows)


@bp.route("/calendar")
def calendar_sync():
    return render_template("couple/calendar_sync.html", conn=_connection(), configured=gcal.is_configured(),
                           preview=_preview(), deposit_days=DEPOSIT_DUE_DAYS)


@bp.route("/calendar/connect")
def calendar_connect():
    if not gcal.is_configured():
        flash("Google Calendar is not set up on this site yet (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET).", "warning")
        return redirect(url_for("couple.calendar_sync"))
    state = secrets.token_urlsafe(24)
    session[STATE_KEY] = state
    return redirect(gcal.auth_url(state))


@bp.route("/calendar/callback")
def calendar_callback():
    expected = session.pop(STATE_KEY, None)
    if not expected or request.args.get("state") != expected:
        flash("That Google sign-in did not come from this page. Please try again.", "danger")
        return redirect(url_for("couple.calendar_sync"))
    if request.args.get("error"):
        flash("Google Calendar was not connected.", "warning")
        return redirect(url_for("couple.calendar_sync"))
    try:
        gcal.connect(current_user, request.args.get("code", ""))
        counts = gcal.sync_user(current_user.id)
    except gcal.CalendarError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("couple.calendar_sync"))
    flash(f"Google Calendar connected. {counts['added']} event{'s' if counts['added'] != 1 else ''} added "
          f"to the \"{gcal.CALENDAR_NAME}\" calendar.", "success")
    return redirect(url_for("couple.calendar_sync"))


@bp.route("/calendar/sync", methods=["POST"])
def calendar_sync_now():
    if _connection() is None:
        return redirect(url_for("couple.calendar_sync"))
    try:
        counts = gcal.sync_user(current_user.id)
    except gcal.CalendarError as exc:
        if exc.disconnected:
            conn = _connection()
            if conn is not None:
                gcal.disconnect(conn, remove_calendar=False)
        flash(exc.message, "danger")
        return redirect(url_for("couple.calendar_sync"))
    if counts is None:
        flash("Google Calendar is not set up on this site.", "warning")
    elif any(counts.values()):
        flash(f"Calendar updated: {counts['added']} added, {counts['updated']} changed, "
              f"{counts['removed']} removed.", "success")
    else:
        flash("Your calendar is already up to date.", "success")
    return redirect(url_for("couple.calendar_sync"))


@bp.route("/calendar/disconnect", methods=["POST"])
def calendar_disconnect():
    conn = _connection()
    if conn is not None:
        gcal.disconnect(conn, remove_calendar=request.form.get("remove_calendar") == "1")
        flash("Google Calendar disconnected.", "success")
    return redirect(url_for("couple.calendar_sync"))
