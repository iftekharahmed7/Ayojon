"""Module 3, member 2: keep Google Calendar up to date by itself.

When a wedding project, wedding function, checklist task, booking request or financial booking is
saved, the couple's Google Calendar (if they connected one) is synced right after the commit, in
the background. "When a date or booking changes, the corresponding calendar event is updated or
removed." Nothing here runs for couples who did not connect a calendar.
"""
from flask import current_app
from sqlalchemy import event
from sqlalchemy.orm import Session

from ..booking_models import BookingRequest
from ..calendar_models import CalendarConnection
from ..extensions import db
from ..models import Booking, Ceremony, ChecklistTask, User, WeddingProject
from .background import after_commit

_KEY = "ayojon_calendar_projects"
WATCHED = (WeddingProject, Ceremony, ChecklistTask, BookingRequest, Booking)


def _project_id(obj):
    return obj.id if isinstance(obj, WeddingProject) else getattr(obj, "project_id", None)


@event.listens_for(Session, "before_flush")
def _collect(session, _flush_context, _instances):
    ids = {_project_id(obj) for obj in (*session.new, *session.dirty, *session.deleted)
           if isinstance(obj, WATCHED)}
    ids.discard(None)
    if not ids or not current_app.config.get("GOOGLE_CLIENT_ID"):
        return
    pending = session.info.get(_KEY)
    if pending is None:
        pending = session.info[_KEY] = set()
        after_commit(sync_projects, pending, session=session)   # the set keeps filling until the commit
    pending.update(ids)


@event.listens_for(Session, "after_commit")
@event.listens_for(Session, "after_rollback")
def _clear(session):
    session.info.pop(_KEY, None)


def sync_projects(project_ids):
    """Background job: sync the calendars of these projects' couples."""
    from .google_calendar import is_configured, sync_user_quietly
    if not project_ids or not is_configured():
        return
    user_ids = [row[0] for row in (
        db.session.query(CalendarConnection.user_id)
        .join(User, User.id == CalendarConnection.user_id)
        .join(WeddingProject, WeddingProject.user_id == User.id)
        .filter(WeddingProject.id.in_(list(project_ids))).all())]
    for user_id in user_ids:
        sync_user_quietly(user_id)
