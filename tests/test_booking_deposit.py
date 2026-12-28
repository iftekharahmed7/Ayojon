"""Booking deposit add-on: amounts and the countdown text (no database needed)."""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from app.models import utcnow
from app.services import booking_deposit as svc


def test_deposit_amount():
    assert svc.deposit_amount(SimpleNamespace(estimated_cost=Decimal("100000"))) == Decimal("20000.00")
    assert svc.deposit_amount(SimpleNamespace(estimated_cost=Decimal("2000"))) == Decimal("1000")
    assert svc.deposit_amount(SimpleNamespace(estimated_cost=None)) == Decimal("5000")


def test_countdown(monkeypatch):
    request = SimpleNamespace(id=1, status="accepted")
    deposit = SimpleNamespace(state="unpaid", amount=Decimal("5000"), pay_by=utcnow() + timedelta(hours=2, minutes=10))
    monkeypatch.setattr(svc, "deposit_of", lambda _id: deposit)
    info = svc.info(request)
    assert info["state"] == "unpaid" and info["hours"] == 2 and not info["expired"]
    deposit.pay_by = utcnow() - timedelta(minutes=1)
    assert svc.info(request)["expired"]
    deposit.state = "released"
    assert svc.info(request) is None
