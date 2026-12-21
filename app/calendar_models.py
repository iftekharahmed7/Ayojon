"""Module 3, member 2: Calendar Sync & Reminders (Google Calendar).

CalendarConnection  a couple's Google account link. The tokens are stored encrypted.
CalendarEventLink   one event Ayojon put in the couple's Google Calendar, so it can be updated or
                    removed later. source_key says what the event is about, for example
                    'wedding', 'ceremony:4', 'booking:7', 'deposit:3', 'task:12'.
"""
from .extensions import db
from .models import utcnow


class CalendarConnection(db.Model):
    __tablename__ = "calendar_connections"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    google_email = db.Column(db.String(255), nullable=False, default="", server_default="")
    refresh_token = db.Column(db.Text, nullable=False)            # encrypted
    access_token = db.Column(db.Text, nullable=True)              # encrypted
    token_expires_at = db.Column(db.DateTime, nullable=True)
    calendar_id = db.Column(db.String(255), nullable=True)        # the "Ayojon wedding" calendar
    connected_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_synced_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.String(255), nullable=False, default="", server_default="")

    user = db.relationship("User")
    events = db.relationship("CalendarEventLink", back_populates="connection", cascade="all, delete-orphan")


class CalendarEventLink(db.Model):
    __tablename__ = "calendar_event_links"
    __table_args__ = (db.UniqueConstraint("connection_id", "source_key"),)

    id = db.Column(db.Integer, primary_key=True)
    connection_id = db.Column(db.Integer, db.ForeignKey("calendar_connections.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    source_key = db.Column(db.String(40), nullable=False)
    google_event_id = db.Column(db.String(255), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)   # changes when the event's details change
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    connection = db.relationship("CalendarConnection", back_populates="events")
