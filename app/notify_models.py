"""Module 3, member 2: Notifications & Email Reminders.

The in-app notification table (Notification) is in models.py. This file adds:
EmailLog     every email the site sends, also the ones it could not send (the admin's outbox)
ReminderLog  which reminders were already sent, so nobody gets the same reminder twice
"""
from .extensions import db
from .models import utcnow

# EmailLog status words
QUEUED = "queued"        # saved, about to be sent
SENT = "sent"
FAILED = "failed"
NOT_SENT = "not_sent"    # email is not set up (no MAIL_USERNAME / MAIL_PASSWORD), or the user turned emails off

EMAIL_STATUS_LABELS = {QUEUED: "Queued", SENT: "Sent", FAILED: "Failed", NOT_SENT: "Not sent"}
EMAIL_STATUS_TAG = {QUEUED: "tag-pending", SENT: "tag-approved", FAILED: "tag-rejected", NOT_SENT: "tag-off"}


class EmailLog(db.Model):
    __tablename__ = "email_log"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    to_email = db.Column(db.String(255), nullable=False)
    subject = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False)
    kind = db.Column(db.String(40), nullable=False, default="notification", index=True)
    status = db.Column(db.String(20), nullable=False, default=QUEUED, index=True)
    error = db.Column(db.String(255), nullable=False, default="", server_default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    sent_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User")

    @property
    def status_label(self):
        return EMAIL_STATUS_LABELS.get(self.status, self.status)

    @property
    def status_tag(self):
        return EMAIL_STATUS_TAG.get(self.status, "")


class ReminderLog(db.Model):
    """One reminder that was sent. key says what it was about, for example 'task:12:due'."""
    __tablename__ = "reminder_log"
    __table_args__ = (db.UniqueConstraint("user_id", "key"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    key = db.Column(db.String(80), nullable=False)
    sent_at = db.Column(db.DateTime, nullable=False, default=utcnow)
