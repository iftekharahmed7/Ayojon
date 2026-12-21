"""In-app notifications with post-commit Firebase push delivery."""

import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

from ..extensions import db
from ..models import Notification, PushDevice

logger = logging.getLogger(__name__)

_PENDING_PUSH_KEY = "ayojon_pending_push_notifications"


def create_notification(user_id, title, message, link=None):
    """Create an in-app notification and queue push delivery after commit."""

    notification = Notification(
        user_id=user_id,
        title=title,
        message=message,
        link=link,
    )

    db.session.add(notification)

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
