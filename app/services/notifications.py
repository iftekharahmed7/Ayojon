"""In-app notifications with post-commit Firebase push delivery.

Module 3, member 2 (Notifications & Email Reminders) adds an email copy: every notification is
also emailed through Gmail (app/services/mailer.py) unless the call says email=False or the user
turned emails off. notify() is a shorter way to call create_notification().
"""

import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

from ..extensions import db
from ..models import Notification, PushDevice, User

logger = logging.getLogger(__name__)

_PENDING_PUSH_KEY = "ayojon_pending_push_notifications"


def create_notification(user_id, title, message, link=None, email=True, kind="notification"):
    """Create an in-app notification, queue push delivery after commit and (Module 3) email it."""

    notification = Notification(
        user_id=user_id,
        title=title[:120],
        message=message[:500],
        link=link,
    )

    db.session.add(notification)

    if email:
        user = db.session.get(User, user_id)
        if user is not None and user.active:
            from .mailer import email_user
            email_user(user, f"Ayojon: {title}", [message], link=link, kind=kind)

    # Capture FIDs now, while the database transaction is still active.
    fids = [
        row[0]
        for row in PushDevice.query.with_entities(PushDevice.fid)
        .filter_by(user_id=user_id)
        .all()
    ]

    if fids:
        pending = db.session.info.setdefault(_PENDING_PUSH_KEY, [])
        for fid in fids:
            pending.append({
                "fid": fid,
                "title": title,
                "message": message,
                "link": link,
            })

    return notification


@event.listens_for(Session, "after_commit")
def _deliver_committed_push_notifications(session):
    """Send queued pushes only after a successful database commit."""

    pending = session.info.pop(_PENDING_PUSH_KEY, [])

    if not pending:
        return

    from .firebase_messaging import send_push_to_fid

    for item in pending:
        try:
            send_push_to_fid(
                fid=item["fid"],
                title=item["title"],
                message=item["message"],
                link=item["link"],
            )
        except Exception:
            # Push delivery must never undo a successful database commit.
            logger.exception("Unexpected error delivering queued push.")


@event.listens_for(Session, "after_rollback")
def _discard_rolled_back_push_notifications(session):
    """Discard pending pushes when a database transaction rolls back."""

    session.info.pop(_PENDING_PUSH_KEY, None)


def notify(user, title, message, link=None, email=True, kind="notification"):
    """create_notification() for a User row (Module 3 notifications)."""
    if user is None:
        return None
    return create_notification(user.id, title, message, link=link, email=email, kind=kind)


def unread_count(user_id):
    return Notification.query.filter_by(user_id=user_id, is_read=False).count()
