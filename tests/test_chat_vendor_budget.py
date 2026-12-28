"""Chatbot add-on: reading amounts and names from a question (no database needed)."""
from decimal import Decimal

from app.services import chat_vendor_budget as svc


def test_amounts():
    assert svc.parse_amount("my holud budget is 1 lakh") == Decimal(100000)
    assert svc.parse_amount("1.5 lakh") == Decimal(150000)
    assert svc.parse_amount("50k") == Decimal(50000)
    assert svc.parse_amount("2 crore") == Decimal(20000000)
    assert svc.parse_amount("৳250,000") == Decimal(250000)
    assert svc.parse_amount("no number here") is None


def test_unknown_name():
    assert svc.unknown_name("Is Moon Light Studio in my budget?") == "Moon Light Studio"
    assert svc.unknown_name("is it in my budget?") is None


def test_over_and_cant_afford_text():
    row = {"vendor": "A", "package": "Std", "cost": Decimal(250000), "fits": False, "rating": None,
           "reviews": 0, "tier": "Premium", "vendor_id": 1}
    result = {"kind": "vendor_over", "category": "Photography", "ceremony": "Gaye Holud", "budget": Decimal(100000),
              "source": "x", "asked_name": "A", "city": "Dhaka", "suggestions": [], "cheapest_any": Decimal(60000),
              "vendor_row": row, "vendor_note": None, "day": __import__("datetime").date(2027, 2, 27)}
    text = svc.canned_reply(result)
    assert text.startswith("No.") and "can't afford" in text and "🙁" in text
