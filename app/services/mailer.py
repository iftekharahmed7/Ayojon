"""Module 3 (member 2) and Module 4: emails through Gmail (Flask-Mail, SMTP).

queue_email() saves the email in the outbox (EmailLog) and sends it after the database commit.
When email is not set up (no MAIL_USERNAME / MAIL_PASSWORD in .env) the email is still saved with
the status "Not sent", so the admin's Email outbox page shows what would have gone out.

Gmail set-up (in .env):
    MAIL_USERNAME=your.address@gmail.com
    MAIL_PASSWORD=the 16-letter app password (Google Account > Security > App passwords)
"""
import logging

from flask import current_app, has_request_context, request
from flask_mail import Message

from ..extensions import db, mail
from ..models import User, utcnow
from ..notify_models import FAILED, NOT_SENT, QUEUED, SENT, EmailLog
from .background import after_commit

log = logging.getLogger("ayojon.mail")
MAX_SUBJECT = 200


def is_configured():
    config = current_app.config
    return bool(config.get("MAIL_USERNAME") and config.get("MAIL_PASSWORD"))


def absolute_url(link):
    """'/couple/bookings' -> 'https://your-site/couple/bookings' (emails need the whole address)."""
    if not link:
        return ""
    if link.startswith(("http://", "https://")):
        return link
    root = request.url_root.rstrip("/") if has_request_context() else current_app.config["SITE_URL"]
    return root + (link if link.startswith("/") else "/" + link)


def queue_email(to_email, subject, body, user=None, kind="notification"):
    """Save an email in the outbox and send it after the commit. The caller commits.

    Returns the EmailLog row. Nothing is sent when email is not set up or the user turned emails off.
    """
    row = EmailLog(user=user, to_email=to_email, subject=subject[:MAX_SUBJECT], body=body, kind=kind)
    if user is not None and not user.email_notifications and kind not in ("receipt",):
        row.status, row.error = NOT_SENT, "The user turned email notifications off."
    elif not is_configured():
        row.status, row.error = NOT_SENT, "Email is not set up (MAIL_USERNAME and MAIL_PASSWORD)."
    else:
        row.status = QUEUED
        after_commit(deliver, row)
    db.session.add(row)
    return row


def email_user(user, subject, lines, link=None, kind="notification"):
    """A short email to a user: greeting, the lines, an optional link and a footer."""
    body = [f"Hi {user.name},", "", *lines]
    if link:
        body += ["", f"Open in Ayojon: {absolute_url(link)}"]
    body += ["", "- Ayojon", ""]
    if kind != "receipt":
        body.append("You get this email because email notifications are on. "
                    "You can turn them off on your Notifications page.")
    return queue_email(user.email, subject, "\n".join(body), user=user, kind=kind)


def deliver(email_id):
    """Send one queued email (runs after the commit, in the background)."""
    row = db.session.get(EmailLog, email_id)
    if row is None or row.status != QUEUED:
        return
    try:
        mail.send(Message(subject=row.subject, recipients=[row.to_email], body=row.body,
                          sender=current_app.config.get("MAIL_DEFAULT_SENDER")))
        row.status, row.sent_at, row.error = SENT, utcnow(), ""
    except Exception as exc:                    # wrong password, no internet, Gmail limit...
        log.warning("Email %s could not be sent: %s", email_id, type(exc).__name__)
        row.status, row.error = FAILED, f"{type(exc).__name__}: {exc}"[:255]
    db.session.commit()


def retry_failed(limit=50):
    """Queue failed emails again (the admin's 'Try again' button). Returns how many."""
    rows = EmailLog.query.filter_by(status=FAILED).order_by(EmailLog.id).limit(limit).all()
    if not is_configured():
        return 0
    for row in rows:
        row.status, row.error = QUEUED, ""
        after_commit(deliver, row)
    return len(rows)


def user_by_id(user_id):
    return db.session.get(User, user_id) if user_id else None
