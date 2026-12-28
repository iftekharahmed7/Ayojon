"""Pay-within-24-hours add-on: the countdown text for a booking waiting for its deposit."""
from datetime import timedelta
from types import SimpleNamespace

from app.models import utcnow
from app.services import payment_hold as svc


def test_countdown_and_expired(monkeypatch):
    booking = SimpleNamespace(id=1, status="pending_deposit")
    monkeypatch.setattr(svc, "hold_of", lambda _id: SimpleNamespace(pay_by=utcnow() + timedelta(hours=23, minutes=30)))
    info = svc.info(booking)
    assert info["hours"] == 23 and not info["expired"] and info["hold_hours"] == 24
    monkeypatch.setattr(svc, "hold_of", lambda _id: SimpleNamespace(pay_by=utcnow() - timedelta(minutes=5)))
    assert svc.info(booking)["expired"]


def test_nothing_to_show_when_not_waiting():
    assert svc.info(SimpleNamespace(id=1, status="confirmed")) is None
    assert svc.info(None) is None
