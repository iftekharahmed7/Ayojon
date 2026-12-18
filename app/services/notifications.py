"""Reusable in-app notification helpers."""

from ..models import Notification


def create_notification(user_id, title, message, link=None):
    """Create a notification for a user without committing the transaction."""

    notification = Notification(
        user_id=user_id,
        title=title,
        message=message,
        link=link,
    )

    from ..extensions import db
    db.session.add(notification)

    return notification
