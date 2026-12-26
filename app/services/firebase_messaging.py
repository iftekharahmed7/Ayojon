"""Firebase Cloud Messaging delivery service."""

import logging
import os

import firebase_admin
from firebase_admin import messaging

from ..models import PushDevice

logger = logging.getLogger(__name__)


def _get_firebase_app():
    try:
        return firebase_admin.get_app()
    except ValueError:
        if not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
            raise RuntimeError(
                "GOOGLE_APPLICATION_CREDENTIALS is not configured."
            )
        return firebase_admin.initialize_app()


def send_push_to_fid(fid, title, message, link=None):
    """Send a data-only push using the stored FCM registration token."""

    try:
        _get_firebase_app()

        payload = messaging.Message(
            data={
                "title": str(title),
                "message": str(message),
                "link": str(link or "/"),
            },
            token=fid,
        )

        messaging.send(payload)
        return True

    except Exception:
        logger.exception("Firebase push delivery failed.")
        return False


def send_push_to_user(user_id, title, message, link=None):
    """Send a best-effort push to all registered devices of a user."""

    devices = PushDevice.query.filter_by(user_id=user_id).all()
    sent = 0

    for device in devices:
        if send_push_to_fid(device.fid, title, message, link):
            sent += 1

    return sent
