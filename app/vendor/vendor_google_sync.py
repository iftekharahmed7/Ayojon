"""Vendor Google Calendar sync (add-on for Module 3, feature 4): the vendor's pages.

The pop-up on the Availability calendar page asks "Sync with Google Calendar?" once. These routes
handle the answer. Every page is protected by vendors_only (an approved vendor) in app/vendor/__init__.py.
The endpoint names start with "calendar_google" so the menu keeps the "Calendar" link highlighted.

/vendor/calendar/google              status page: what is synced, sync now, turn off
/vendor/calendar/google/connect      Yes: send the vendor to Google to allow access (POST)
/vendor/calendar/google/callback     Google sends them back here with a code
/vendor/calendar/google/decline      No thanks (POST)
/vendor/calendar/google/sync         sync now (POST)
/vendor/calendar/google/disconnect   turn sync off (POST)
The Google part is in app/services/vendor_google_calendar.py.
"""
import secrets

from flask import flash, redirect, render_template, request, session, url_for

from ..services import vendor_google_calendar as vgcal
from . import bp
from .routes import my_profile

STATE_KEY = "vendor_google_calendar_state"

# Listen for booking changes, so the vendor's Google Calendar follows by itself.
vgcal.register()


@bp.context_processor
def _vendor_google_for_templates():
    """Gives the pop-up template what it needs. A function, so it only queries when used."""
    def vendor_google():
        profile = my_profile()
        link = vgcal.link_of(profile.id) if profile is not None else None
        return {
            "ask": link is None,                                   # no answer yet: show the pop-up
            "connected": link is not None and link.is_connected,
            "declined": link is not None and not link.is_connected,
            "email": link.google_email if link is not None else "",
            "synced": len(link.events) if link is not None and link.is_connected else 0,
            "missing": vgcal.upcoming_unsynced(profile.id) if profile is not None else 0,
        }
    return {"vendor_google": vendor_google}


@bp.route("/calendar/google", endpoint="calendar_google_page")
def google_page():
    profile = my_profile()
    link = vgcal.link_of(profile.id)
    connected = link is not None and link.is_connected
    return render_template(
        "vendor/vendor_google_sync.html", profile=profile, link=link, connected=connected,
        configured=vgcal.is_configured(), redirect_uri=vgcal.redirect_uri(),
        rows=vgcal.synced_rows(link) if connected else [],
        missing=vgcal.upcoming_unsynced(profile.id), calendar_name=vgcal.CALENDAR_NAME)


@bp.route("/calendar/google/connect", methods=["POST"], endpoint="calendar_google_connect")
def google_connect():
    if not vgcal.is_configured():
        flash("Google Calendar is not set up on this site yet (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET). "
              "Ask the site owner, or see the setup steps below.", "warning")
        return redirect(url_for("vendor.calendar_google_page"))
    state = secrets.token_urlsafe(24)
    session[STATE_KEY] = state              # checked when Google sends the vendor back
    return redirect(vgcal.auth_url(state))


@bp.route("/calendar/google/callback", endpoint="calendar_google_callback")
def google_callback():
    expected = session.pop(STATE_KEY, None)
    if not expected or not secrets.compare_digest(expected, request.args.get("state", "")):
        flash("That Google sign-in did not come from this page. Please try again.", "danger")
        return redirect(url_for("vendor.calendar_google_page"))
    if request.args.get("error"):
        flash("Google Calendar was not connected.", "warning")
        return redirect(url_for("vendor.calendar"))
    profile = my_profile()
    try:
        vgcal.connect(profile.id, request.args.get("code", ""))
        counts = vgcal.sync_vendor(profile.id)
    except vgcal.VendorCalendarError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("vendor.calendar_google_page"))
    added = counts["added"] if counts else 0
    flash(f"Google Calendar connected. {added} booking{'s' if added != 1 else ''} added to the "
          f"\"{vgcal.CALENDAR_NAME}\" calendar.", "success")
    return redirect(url_for("vendor.calendar_google_page"))


@bp.route("/calendar/google/decline", methods=["POST"], endpoint="calendar_google_decline")
def google_decline():
    vgcal.decline(my_profile().id)
    flash("OK, your calendar will not be synced. You can turn it on any time from the Google Calendar page.", "success")
    return redirect(url_for("vendor.calendar"))


@bp.route("/calendar/google/sync", methods=["POST"], endpoint="calendar_google_sync")
def google_sync():
    profile = my_profile()
    link = vgcal.link_of(profile.id)
    if link is None or not link.is_connected:
        return redirect(url_for("vendor.calendar_google_page"))
    try:
        counts = vgcal.sync_vendor(profile.id)
    except vgcal.VendorCalendarError as exc:
        if exc.disconnected:
            vgcal.disconnect(link)
        flash(exc.message, "danger")
        return redirect(url_for("vendor.calendar_google_page"))
    if counts is None:
        flash("Google Calendar is not set up on this site.", "warning")
    elif any(counts.values()):
        flash(f"Google Calendar updated: {counts['added']} added, {counts['updated']} changed, "
              f"{counts['removed']} removed.", "success")
    else:
        flash("Your Google Calendar is already up to date.", "success")
    return redirect(url_for("vendor.calendar_google_page"))


@bp.route("/calendar/google/disconnect", methods=["POST"], endpoint="calendar_google_disconnect")
def google_disconnect():
    link = vgcal.link_of(my_profile().id)
    if link is not None and link.is_connected:
        vgcal.disconnect(link, remove_calendar=request.form.get("remove_calendar") == "1")
        flash("Google Calendar sync is off.", "success")
    return redirect(url_for("vendor.calendar_google_page"))
