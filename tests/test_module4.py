"""Module 4: the outside APIs - bKash deposits, Claude / OpenAI, the AI planner and Google Maps."""
import io
import json
import re
import urllib.error
from decimal import Decimal

import pytest

from app import booking_models as b
from app.booking_models import BookingRequest
from app.extensions import db
from app.models import (Booking, CustomPackage, Notification, Package, PaymentTransaction, QuoteRequest, User,
                        VendorProfile, VendorQuote, WeddingProject)
from app.notify_models import EmailLog
from app.seed import DEMO_PASSWORD, seed_demo, seed_demo_reviews
from app.services import ai_chat, ai_planner, payment_gateway

from .conftest import login, logout


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()
        seed_demo_reviews()
        db.session.commit()


def as_couple(client):
    logout(client)
    login(client, "couple@ayojon.test", DEMO_PASSWORD)


def pending_deposit(app, deposit="20000.00"):
    """A booking the vendor accepted, waiting for the couple's deposit. Returns its id."""
    with app.app_context():
        couple = User.query.filter_by(email="couple@ayojon.test").one()
        project = couple.project
        vendor = VendorProfile.query.filter_by(business_name="Lens & Lace Photography").one()
        day = project.wedding_date
        quote_request = QuoteRequest(project_id=project.id, couple_id=couple.id, vendor_id=vendor.id,
                                     vendor_name_snapshot=vendor.business_name, category_name_snapshot="Photography",
                                     wedding_date=day, guest_count=300, requirements="Two photographers")
        db.session.add(quote_request)
        db.session.flush()
        quote = VendorQuote(request_id=quote_request.id, subtotal=Decimal("100000"), total=Decimal("100000"))
        request_row = BookingRequest(project_id=project.id, vendor_id=vendor.id, service_date=day, guest_count=300,
                                     status=b.ACCEPTED, decided_at=None)
        db.session.add_all([quote, request_row])
        db.session.flush()
        booking = Booking(request_id=quote_request.id, booking_request_id=request_row.id, quote_id=quote.id,
                          project_id=project.id, vendor_id=vendor.id, category_id=vendor.category_id,
                          wedding_date=day, agreed_amount=Decimal("100000"), deposit_amount=Decimal(deposit),
                          status="pending_deposit")
        db.session.add(booking)
        db.session.commit()
        return booking.id


# ----- bKash deposits ------------------------------------------------------------------------
def test_deposit_through_the_demo_bkash_page(app, client, demo):
    booking_id = pending_deposit(app)
    as_couple(client)
    assert "Pay Deposit with bKash" in client.get(f"/couple/checkout/{booking_id}").get_data(as_text=True)
    response = client.post(f"/couple/checkout/{booking_id}/bkash")
    payment_id = re.search(r"/payments/demo/(DEMO-[0-9A-F]+)", response.location).group(1)
    page = client.get(response.location).get_data(as_text=True)
    back = re.search(r'name="back" value="([^"]+)"', page).group(1).replace("&amp;", "&")
    answer = client.post(f"/payments/demo/{payment_id}/answer", data={"back": back, "status": "success"})
    html = client.get(answer.location, follow_redirects=True).get_data(as_text=True)
    assert "booking is confirmed" in html and "Transaction id" in html
    with app.app_context():
        booking = db.session.get(Booking, booking_id)
        transaction = PaymentTransaction.query.one()
        assert booking.status == "confirmed" and transaction.status == "success" and transaction.provider == "demo"
        receipt = EmailLog.query.filter_by(kind="receipt").one()
        assert transaction.merchant_reference in receipt.subject and "৳20,000" in receipt.body
        assert Notification.query.filter_by(title="Deposit received").count() == 1


class FakeBkash:
    class BkashError(Exception):
        pass

    def __init__(self):
        self.amount, self.executed = "20000.00", 0

    def create_payment(self, amount, invoice, callback_url, payer_reference):
        return {"paymentID": "TRDEP1", "bkashURL": "https://sandbox.payment.bkash.com/?paymentID=TRDEP1"}

    def execute_payment(self, payment_id):
        self.executed += 1
        return {"transactionStatus": "Completed", "amount": self.amount, "trxID": "BKDEP9"}

    query_payment = execute_payment


@pytest.fixture
def fake_bkash(monkeypatch):
    for name in ("BKASH_USERNAME", "BKASH_PASSWORD", "BKASH_APP_KEY", "BKASH_APP_SECRET"):
        monkeypatch.setenv(name, "sandbox")
    fake = FakeBkash()
    monkeypatch.setattr(payment_gateway, "_bkash", lambda: fake)
    return fake


def test_deposit_through_bkash_is_checked_with_bkash(app, client, demo, fake_bkash):
    booking_id = pending_deposit(app)
    as_couple(client)
    assert client.post(f"/couple/checkout/{booking_id}/bkash").location.startswith("https://sandbox.payment.bkash.com")
    # bKash sends the browser back; the callback works without trusting the browser.
    logout(client)
    client.get("/couple/payments/bkash/callback?paymentID=TRDEP1&status=success")
    client.get("/couple/payments/bkash/callback?paymentID=TRDEP1&status=success")      # refreshed page
    with app.app_context():
        assert db.session.get(Booking, booking_id).status == "confirmed"
        assert PaymentTransaction.query.one().provider_transaction_id == "BKDEP9"
    assert fake_bkash.executed == 1


def test_deposit_with_the_wrong_amount_is_not_accepted(app, client, demo, fake_bkash):
    fake_bkash.amount = "10.00"
    booking_id = pending_deposit(app)
    as_couple(client)
    client.post(f"/couple/checkout/{booking_id}/bkash")
    client.get("/couple/payments/bkash/callback?paymentID=TRDEP1&status=success")
    with app.app_context():
        assert db.session.get(Booking, booking_id).status == "pending_deposit"
        assert PaymentTransaction.query.one().status == "failed"


def test_only_one_open_bkash_payment_at_a_time(app, client, demo, fake_bkash):
    booking_id = pending_deposit(app)
    as_couple(client)
    client.post(f"/couple/checkout/{booking_id}/bkash")
    html = client.post(f"/couple/checkout/{booking_id}/bkash", follow_redirects=True).get_data(as_text=True)
    assert "started a few minutes ago" in html


# ----- Claude API and OpenAI API -----------------------------------------------------------------
class FakeHTTP:
    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        return io.BytesIO(json.dumps(self.answer).encode())


@pytest.fixture
def no_ai_keys(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "AI_PROVIDER"):
        monkeypatch.delenv(name, raising=False)


def test_provider_choice(monkeypatch, no_ai_keys):
    assert ai_chat.provider() is None
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    assert ai_chat.provider() == "gemini"
    monkeypatch.setenv("OPENAI_API_KEY", "o")
    assert ai_chat.provider() == "openai"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    assert ai_chat.provider() == "anthropic"
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    assert ai_chat.provider() == "gemini"


def test_claude_api_request(monkeypatch, no_ai_keys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    http = FakeHTTP({"content": [{"type": "text", "text": "**Book** the venue first."}], "stop_reason": "end_turn"})
    monkeypatch.setattr(ai_chat.urllib.request, "urlopen", http)
    reply = ai_chat.ask("system rules", [("user", "Hi"), ("assistant", "Hello"), ("user", "What first?")])
    assert reply == "Book the venue first."                                        # markdown removed
    sent = http.requests[0]
    body = json.loads(sent.data)
    assert sent.full_url == ai_chat.ANTHROPIC_URL and sent.get_header("X-api-key") == "secret"
    assert body["system"] == "system rules" and body["model"] == "claude-haiku-5-5"
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]


def test_openai_api_request(monkeypatch, no_ai_keys):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    http = FakeHTTP({"choices": [{"message": {"content": "Kacchi is popular."}, "finish_reason": "stop"}]})
    monkeypatch.setattr(ai_chat.urllib.request, "urlopen", http)
    assert ai_chat.ask("rules", [("user", "Menu?")]) == "Kacchi is popular."
    body = json.loads(http.requests[0].data)
    assert body["messages"][0] == {"role": "system", "content": "rules"} and "max_completion_tokens" in body


def test_busy_ai_gives_the_friendly_message(monkeypatch, no_ai_keys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")

    def busy(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 529, "Overloaded", {}, io.BytesIO(b"{}"))
    monkeypatch.setattr(ai_chat.urllib.request, "urlopen", busy)
    with pytest.raises(ai_chat.AIUnavailable) as error:
        ai_chat.ask("rules", [("user", "বাজেট কত?")])
    assert error.value.reason == "busy" and "ব্যস্ত" in error.value.message           # answered in Bangla


# ----- the AI planner ----------------------------------------------------------------------------------
def test_planner_without_ai_uses_real_vendors_and_rules(app, client, demo, no_ai_keys):
    as_couple(client)
    html = client.post("/couple/planner", data={"category": [], "wishes": ""}).get_data(as_text=True)
    assert "Choose at least one kind of vendor" in html
    with app.app_context():
        from app.models import ServiceCategory
        ids = [str(row.id) for row in ServiceCategory.query.filter(ServiceCategory.name.in_(["Venue", "Photography"]))]
    html = client.post("/couple/planner", data={"category": ids}).get_data(as_text=True)
    assert "Made by simple rules" in html and "Free on your date" in html
    # Banani and Dhanmondi are booked on the demo wedding day, so they are never suggested.
    assert "Banani Lake View" not in html and "Dhanmondi Rooftop Venue" not in html
    assert "Lens &amp; Lace Photography" in html


def test_planner_keeps_only_real_options_from_the_ai(app, client, demo, monkeypatch):
    with app.app_context():
        gold = Package.query.filter_by(name="Gold").one().id
        from app.models import ServiceCategory
        photo = str(ServiceCategory.query.filter_by(name="Photography").one().id)
    answer = json.dumps({"summary": "A balanced plan.", "tips": ["Book the photographer first."],
                         "picks": [{"package_id": 999999, "reason": "Invented vendor"},
                                   {"package_id": gold, "reason": "Great reviews and inside the budget."}]})
    seen = {}

    def fake_ask(system_text, messages, **_kwargs):
        seen["prompt"] = messages[-1][1]
        return answer
    monkeypatch.setattr(ai_chat, "is_configured", lambda: True)
    monkeypatch.setattr(ai_chat, "provider", lambda: "anthropic")
    monkeypatch.setattr(ai_chat, "ask", fake_ask)
    as_couple(client)
    html = client.post("/couple/planner", data={"category": [photo], "wishes": "Candid photos please"}).get_data(as_text=True)
    assert "Made by Claude (Anthropic)" in html and "Great reviews and inside the budget." in html
    assert "Invented vendor" not in html and "A balanced plan." in html
    assert "Candid photos please" in seen["prompt"] and str(gold) in seen["prompt"]


def test_ai_answer_that_is_not_json_falls_back_to_rules(app, demo, monkeypatch):
    monkeypatch.setattr(ai_chat, "is_configured", lambda: True)
    monkeypatch.setattr(ai_chat, "ask", lambda *args, **kwargs: "Sorry, I cannot help.")
    with app.test_request_context():
        project = WeddingProject.query.join(User).filter(User.email == "couple@ayojon.test").one()
        plan = ai_planner.make_plan(project, ai_planner.active_categories())
        assert plan["source"] == "rules" and "could not be used" in plan["note"]
        assert all(row["option"] is None or row["option"]["package_id"] for row in plan["rows"])


def test_saving_the_plan_as_a_custom_package(app, client, demo, no_ai_keys):
    with app.app_context():
        gold = Package.query.filter_by(name="Gold").one().id
        kacchi = Package.query.filter_by(name="Kacchi Menu").one().id
    as_couple(client)
    response = client.post("/couple/planner/save", data={"package_id": [str(gold), str(kacchi)]})
    assert response.status_code == 302 and "/couple/builder/" in response.location
    with app.app_context():
        saved = CustomPackage.query.one()
        assert sorted(item.package_id for item in saved.items) == sorted([gold, kacchi])
        assert len(saved.budgets) == 2


# ----- Google Maps ------------------------------------------------------------------------------------
def test_google_maps_is_used_only_with_a_key(app, client, demo):
    assert "google-maps-settings" not in client.get("/vendors").get_data(as_text=True)
    app.config["GOOGLE_MAPS_API_KEY"] = "maps-key"
    html = client.get("/vendors").get_data(as_text=True)
    assert '"key": "maps-key"' in html and "leaflet.js" in html               # Leaflet stays as the backup


def test_payment_gateway_callbacks_do_not_need_the_login_cookie(client):
    """SSLCOMMERZ calls the IPN from its server and POSTs the success page cross-site (no login cookie)."""
    for url in ("/couple/payments/sslcommerz/ipn", "/couple/payments/sslcommerz/success"):
        response = client.post(url, data={"tran_id": "AYJ-unknown"})
        assert response.status_code == 404 and b"Payment record not found" in response.data
    assert client.get("/couple/bookings").status_code == 302                  # other couple pages still need a login


def test_planner_with_gemini_reads_a_long_answer(app, client, demo, monkeypatch, no_ai_keys):
    """The team's AI is Gemini. A full plan in Bangla can be longer than a chat reply (4,000 characters)."""
    with app.app_context():
        gold = Package.query.filter_by(name="Gold").one().id
        from app.models import ServiceCategory
        photo = str(ServiceCategory.query.filter_by(name="Photography").one().id)
    plan = {"summary": "বাজেটের মধ্যে একটি পরিকল্পনা। " * 160,          # about 4,800 characters
            "tips": ["আগে ফটোগ্রাফার বুক করুন।"],
            "picks": [{"package_id": gold, "reason": "ভালো রিভিউ এবং বাজেটের মধ্যে।"}]}
    answer = {"candidates": [{"content": {"parts": [{"text": "```json\n" + json.dumps(plan, ensure_ascii=False) + "\n```"}]},
                              "finishReason": "STOP"}]}
    assert len(json.dumps(plan, ensure_ascii=False)) > ai_chat.MAX_REPLY_CHARS
    http = FakeHTTP(answer)
    monkeypatch.setenv("GEMINI_API_KEY", "free-key")
    monkeypatch.setattr(ai_chat.urllib.request, "urlopen", http)
    as_couple(client)
    html = client.post("/couple/planner", data={"category": [photo], "wishes": "ক্যান্ডিড ছবি চাই"}).get_data(as_text=True)
    assert "Made by Gemini (Google)" in html and "ভালো রিভিউ এবং বাজেটের মধ্যে।" in html
    body = json.loads(http.requests[0].data)
    assert body["generationConfig"]["maxOutputTokens"] == ai_planner.PLAN_TOKENS
    assert http.requests[0].get_header("X-goog-api-key") == "free-key"

# ----- SSLCOMMERZ payment verification tests -------------------------------

def _start_test_sslcommerz_payment(app, client, booking_id, monkeypatch):
    from app.couple import payments as couple_payments

    monkeypatch.setattr(
        couple_payments,
        "create_payment",
        lambda **kwargs: {
            "GatewayPageURL": "https://sandbox.sslcommerz.test/checkout"
        },
    )

    as_couple(client)
    response = client.post(f"/couple/checkout/{booking_id}/pay")

    assert response.status_code == 302
    assert response.location == "https://sandbox.sslcommerz.test/checkout"

    with app.app_context():
        transaction = PaymentTransaction.query.filter_by(
            booking_id=booking_id,
            provider="sslcommerz",
        ).one()
        return transaction.merchant_reference


def test_sslcommerz_success_verifies_payment_and_ignores_duplicate_callback(
    app, client, demo, monkeypatch
):
    from app.couple import payments as couple_payments

    booking_id = pending_deposit(app)
    reference = _start_test_sslcommerz_payment(
        app, client, booking_id, monkeypatch
    )

    calls = []

    def fake_validate(val_id):
        calls.append(val_id)
        return {
            "status": "VALID",
            "tran_id": reference,
            "amount": "20000.00",
            "currency": "BDT",
            "bank_tran_id": "SSL-BANK-001",
            "val_id": val_id,
            "risk_level": "0",
        }

    monkeypatch.setattr(couple_payments, "validate_payment", fake_validate)

    payload = {"tran_id": reference, "val_id": "SSL-VALIDATION-001"}

    first = client.post("/couple/payments/sslcommerz/ipn", data=payload)
    second = client.post("/couple/payments/sslcommerz/ipn", data=payload)

    assert first.status_code == 302
    assert second.status_code == 200
    assert b"already verified" in second.data.lower()
    assert calls == ["SSL-VALIDATION-001"]

    with app.app_context():
        booking = db.session.get(Booking, booking_id)
        transaction = PaymentTransaction.query.filter_by(
            merchant_reference=reference
        ).one()

        assert booking.status == "confirmed"
        assert transaction.status == "success"
        assert transaction.provider_transaction_id == "SSL-BANK-001"


def test_sslcommerz_rejects_wrong_amount(
    app, client, demo, monkeypatch
):
    from app.couple import payments as couple_payments

    booking_id = pending_deposit(app)
    reference = _start_test_sslcommerz_payment(
        app, client, booking_id, monkeypatch
    )

    monkeypatch.setattr(
        couple_payments,
        "validate_payment",
        lambda val_id: {
            "status": "VALID",
            "tran_id": reference,
            "amount": "10.00",
            "currency": "BDT",
            "bank_tran_id": "SSL-WRONG-AMOUNT",
        },
    )

    response = client.post(
        "/couple/payments/sslcommerz/ipn",
        data={"tran_id": reference, "val_id": "SSL-VALIDATION-002"},
    )

    assert response.status_code == 400

    with app.app_context():
        assert db.session.get(Booking, booking_id).status == "pending_deposit"
        transaction = PaymentTransaction.query.filter_by(
            merchant_reference=reference
        ).one()
        assert transaction.status == "pending"


def test_sslcommerz_rejects_unvalidated_gateway_status(
    app, client, demo, monkeypatch
):
    from app.couple import payments as couple_payments

    booking_id = pending_deposit(app)
    reference = _start_test_sslcommerz_payment(
        app, client, booking_id, monkeypatch
    )

    monkeypatch.setattr(
        couple_payments,
        "validate_payment",
        lambda val_id: {
            "status": "FAILED",
            "tran_id": reference,
            "amount": "20000.00",
            "currency": "BDT",
        },
    )

    response = client.post(
        "/couple/payments/sslcommerz/ipn",
        data={"tran_id": reference, "val_id": "SSL-VALIDATION-003"},
    )

    assert response.status_code == 400

    with app.app_context():
        assert db.session.get(Booking, booking_id).status == "pending_deposit"
        transaction = PaymentTransaction.query.filter_by(
            merchant_reference=reference
        ).one()
        assert transaction.status == "pending"


def test_sslcommerz_risk_level_one_requires_manual_review(
    app, client, demo, monkeypatch
):
    from app.couple import payments as couple_payments

    booking_id = pending_deposit(app)
    reference = _start_test_sslcommerz_payment(
        app, client, booking_id, monkeypatch
    )

    monkeypatch.setattr(
        couple_payments,
        "validate_payment",
        lambda val_id: {
            "status": "VALID",
            "tran_id": reference,
            "amount": "20000.00",
            "currency": "BDT",
            "bank_tran_id": "SSL-RISK-001",
            "risk_level": "1",
        },
    )

    response = client.post(
        "/couple/payments/sslcommerz/ipn",
        data={"tran_id": reference, "val_id": "SSL-VALIDATION-004"},
    )

    assert response.status_code == 202
    assert b"additional review" in response.data.lower()

    with app.app_context():
        assert db.session.get(Booking, booking_id).status == "pending_deposit"
        transaction = PaymentTransaction.query.filter_by(
            merchant_reference=reference
        ).one()
        assert transaction.status == "pending"


def test_sslcommerz_does_not_start_duplicate_pending_payment(
    app, client, demo, monkeypatch
):
    from app.couple import payments as couple_payments

    booking_id = pending_deposit(app)
    calls = []

    def fake_create_payment(**kwargs):
        calls.append(kwargs)
        return {"GatewayPageURL": "https://sandbox.sslcommerz.test/checkout"}

    monkeypatch.setattr(
        couple_payments, "create_payment", fake_create_payment
    )

    as_couple(client)

    first = client.post(f"/couple/checkout/{booking_id}/pay")
    second = client.post(f"/couple/checkout/{booking_id}/pay")

    assert first.status_code == 302
    assert second.status_code == 302
    assert len(calls) == 1

    with app.app_context():
        assert PaymentTransaction.query.filter_by(
            booking_id=booking_id,
            provider="sslcommerz",
            status="pending",
        ).count() == 1
