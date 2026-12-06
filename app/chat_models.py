"""Saved AI chat history (Module 2, feature 4)."""
from .extensions import db
from .models import utcnow


class ChatMessage(db.Model):
    """One message in a couple's chat with the AI wedding assistant."""
    __tablename__ = "chat_messages"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = db.Column(db.String(10), nullable=False)           # "user" or "assistant"
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
