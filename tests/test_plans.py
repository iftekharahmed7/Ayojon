"""Module 3, member 1: Vendor Plans & Featured Listings (and the bKash part of Module 4)."""
import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import constants as c
from app.extensions import db
from app.models import Notification, PortfolioPhoto, User, VendorProfile
from app.notify_models import EmailLog
from app.plan_models import PlanPayment, VendorProfileView
from app.seed import DEMO_PASSWORD, seed_demo
from app.services import payment_gateway, plans
from app.utils import set_setting, today_bd

from .conftest import admin_login, login, logout


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()


def vendor_id(app, email="lenslace@ayojon.test"):
    with app.app_context():
        return (VendorProfile.query.join(User, VendorProfile.user_id == User.id)
                .filter(User.email == email).one().id)


def as_vendor(client, email="lenslace@ayojon.test"):
    logout(client)
    login(client, email, DEMO_PASSWORD)


def buy(client, plan="standard", months="1", status="success"):
    """Pay for a plan through the demo payment page. Returns the final page."""
    response = client.post("/vendor/plan/pay", data={"plan": plan, "months": months})
    assert response.status_code == 302 and "/payments/demo/" in response.location
    page = client.get(response.location).get_data(as_text=True)
    assert "DEMO PAYMENT - no money moves" in page
    payment_id = re.search(r"/payments/demo/(DEMO-[0-9A-F]+)", response.location).group(1)
    back = re.search(r'name="back" value="([^"]+)"', page).group(1).replace("&amp;", "&")
    answer = client.post(f"/payments/demo/{payment_id}/answer", data={"back": back, "status": status})
    return client.get(answer.location, follow_redirects=True).get_data(as_text=True)


def test_free_vendor_sees_the_plans_and_admin_prices(app, client, demo):
    with app.app_context():
        set_setting("plan_price_standard", "2000")
        db.session.commit()
    as_vendor(client)
    html = client.get("/vendor/plan").get_data(as_text=True)
    assert "You are on" in html and "Free" in html and "৳2,000" in html and "৳3,500" in html
    assert "Analytics (how many couples" in client.get("/vendor/analytics").get_data(as_text=True)


def test_paying_for_a_plan_switches_it_on_and_sends_a_receipt(app, client, demo):
    vid = vendor_id(app)
    as_vendor(client)
    html = buy(client, "premium", "3")
    assert "Payment received" in html and "Premium plan is active" in html and "Receipt" in html
    with app.app_context():
        profile = db.session.get(VendorProfile, vid)
        assert plans.current_plan(profile) == c.PLAN_PREMIUM
        assert profile.plan_expires_on == today_bd() + timedelta(days=89)
        payment = PlanPayment.query.one()
        assert payment.status == "paid" and payment.amount == Decimal("10500.00") and payment.trx_id.startswith("DEMO-TRX-")
        receipt = EmailLog.query.filter_by(kind="receipt").one()
        assert receipt.to_email == "lenslace@ayojon.test" and payment.invoice_number in receipt.body
        assert Notification.query.filter_by(title="Premium plan is active").count() == 1
    # Paying again for the same plan adds the months after the current end date.
    buy(client, "premium", "1")
    with app.app_context():
        assert db.session.get(VendorProfile, vid).plan_expires_on == today_bd() + timedelta(days=119)


def test_failed_or_cancelled_payment_changes_nothing(app, client, demo):
    vid = vendor_id(app)
    as_vendor(client)
    assert "did not go through" in buy(client, status="failure")
    assert "was cancelled" in buy(client, status="cancel")
    with app.app_context():
        assert plans.current_plan(db.session.get(VendorProfile, vid)) == c.PLAN_FREE
        assert [row.status for row in PlanPayment.query.order_by(PlanPayment.id)] == ["failed", "cancelled"]


def test_switching_plans_warns_and_starts_today(app, client, demo):
    vid = vendor_id(app)
    as_vendor(client)
    buy(client, "standard", "1")
    assert "replaces it" in client.get("/vendor/plan").get_data(as_text=True)
    buy(client, "premium", "1")
    with app.app_context():
        profile = db.session.get(VendorProfile, vid)
        assert profile.plan == "premium" and profile.plan_expires_on == today_bd() + timedelta(days=29)


def test_an_expired_plan_counts_as_free(app, demo):
    with app.app_context():
        profile = db.session.get(VendorProfile, vendor_id(app))
        profile.plan, profile.plan_expires_on = "premium", today_bd() - timedelta(days=1)
        assert plans.current_plan(profile) == c.PLAN_FREE and not plans.is_featured(profile)


def test_wrong_plan_choices_are_refused(app, client, demo):
    as_vendor(client)
    for data in ({"plan": "gold", "months": "1"}, {"plan": "standard", "months": "5"}, {"plan": "free", "months": "1"}):
        html = client.post("/vendor/plan/pay", data=data, follow_redirects=True).get_data(as_text=True)
        assert "Choose" in html
    with app.app_context():
        assert PlanPayment.query.count() == 0


def test_featured_vendors_are_shown_as_an_ad_in_search(app, client, demo):
    assert "Featured vendors" not in client.get("/vendors").get_data(as_text=True)
    as_vendor(client, "bananilake@ayojon.test")
    buy(client, "standard")
    as_vendor(client, "lenslace@ayojon.test")
    buy(client, "premium")
    logout(client)
    html = client.get("/vendors").get_data(as_text=True)
    box = html.split('id="featured-title"')[1].split('id="results"')[0]
    assert ">Ad<" in html and box.index("Lens &amp; Lace") < box.index("Banani Lake View")   # Premium first
    # Only vendors that match the search are featured.
    assert "Featured vendors" not in client.get("/vendors?city=Sylhet").get_data(as_text=True)


def test_paid_plans_allow_more_photos(app, client, demo):
    app.config["MAX_PORTFOLIO_PHOTOS"] = 1
    vid = vendor_id(app)
    with app.app_context():
        db.session.add(PortfolioPhoto(vendor_id=vid, filename="one.jpg"))
        db.session.commit()
    as_vendor(client)
    assert "(1 of 1)" in client.get("/vendor/dashboard").get_data(as_text=True)
    buy(client, "standard")
    assert "(1 of 30)" in client.get("/vendor/dashboard").get_data(as_text=True)


def test_profile_views_are_counted_once_per_visitor_and_not_for_the_owner(app, client, demo):
    vid = vendor_id(app)
    client.get(f"/vendors/{vid}")
    client.get(f"/vendors/{vid}")                 # same visitor, same day
    other = app.test_client()
    other.get(f"/vendors/{vid}")
    as_vendor(client)
    client.get(f"/vendors/{vid}")                 # the vendor's own visit
    with app.app_context():
        assert VendorProfileView.query.filter_by(vendor_id=vid, day=today_bd()).one().views == 2


def test_paid_vendor_sees_analytics(app, client, demo):
    vid = vendor_id(app)
    app.test_client().get(f"/vendors/{vid}")
    as_vendor(client)
    buy(client, "standard")
    html = client.get("/vendor/analytics").get_data(as_text=True)
    assert "Profile views" in html and "Day by day" in html and "All-time profile views: 1" in html


def test_admin_sees_plan_payments(app, client, demo, admin):
    as_vendor(client)
    buy(client, "standard")
    logout(client)
    admin_login(client)
    html = client.get("/admin/plan-payments").get_data(as_text=True)
    assert "Lens &amp; Lace Photography" in html and "Vendors on a paid plan" in html and "৳1,500" in html


# ----- Module 4: the real bKash calls (bKash itself is replaced by a fake) --------------------
class FakeBkash:
    def __init__(self, amount="1500.00", status="Completed"):
        self.amount, self.status, self.calls = amount, status, []

    def create_payment(self, amount, invoice, callback_url, payer_reference):
        self.calls.append(("create", str(amount), callback_url))
        return {"paymentID": "TR0011ABC", "bkashURL": "https://sandbox.payment.bkash.com/?paymentID=TR0011ABC"}

    def execute_payment(self, payment_id):
        self.calls.append(("execute", payment_id))
        return {"transactionStatus": self.status, "amount": self.amount, "trxID": "BKX123"}

    def query_payment(self, payment_id):
        return self.execute_payment(payment_id)

    class BkashError(Exception):
        pass


@pytest.fixture
def fake_bkash(monkeypatch):
    for name in ("BKASH_USERNAME", "BKASH_PASSWORD", "BKASH_APP_KEY", "BKASH_APP_SECRET"):
        monkeypatch.setenv(name, "sandbox")
    fake = FakeBkash()
    monkeypatch.setattr(payment_gateway, "_bkash", lambda: fake)
    return fake


def test_plan_paid_through_bkash(app, client, demo, fake_bkash):
    vid = vendor_id(app)
    as_vendor(client)
    response = client.post("/vendor/plan/pay", data={"plan": "standard", "months": "1"})
    assert response.location.startswith("https://sandbox.payment.bkash.com/")
    assert fake_bkash.calls[0][2].endswith("/vendor/plan/callback")
    html = client.get("/vendor/plan/callback?paymentID=TR0011ABC&status=success", follow_redirects=True).get_data(as_text=True)
    assert "Payment received through bKash" in html and "BKX123" in html
    with app.app_context():
        assert plans.current_plan(db.session.get(VendorProfile, vid)) == c.PLAN_STANDARD
    # Opening the callback again does not pay twice.
    client.get("/vendor/plan/callback?paymentID=TR0011ABC&status=success")
    assert [call[0] for call in fake_bkash.calls].count("execute") == 1


def test_bkash_amount_must_match(app, client, demo, fake_bkash):
    fake_bkash.amount = "1.00"
    vid = vendor_id(app)
    as_vendor(client)
    client.post("/vendor/plan/pay", data={"plan": "standard", "months": "1"})
    html = client.get("/vendor/plan/callback?paymentID=TR0011ABC&status=success", follow_redirects=True).get_data(as_text=True)
    assert "did not confirm" in html
    with app.app_context():
        assert plans.current_plan(db.session.get(VendorProfile, vid)) == c.PLAN_FREE


def test_another_vendor_cannot_use_my_payment(app, client, demo, fake_bkash):
    as_vendor(client)
    client.post("/vendor/plan/pay", data={"plan": "standard", "months": "1"})
    as_vendor(client, "shapla@ayojon.test")
    html = client.get("/vendor/plan/callback?paymentID=TR0011ABC&status=success", follow_redirects=True).get_data(as_text=True)
    assert "could not find that payment" in html


def test_demo_payments_are_off_in_production(app, client, demo):
    app.config["ALLOW_DEMO_PAYMENTS"] = False
    as_vendor(client)
    html = client.post("/vendor/plan/pay", data={"plan": "standard", "months": "1"}, follow_redirects=True).get_data(as_text=True)
    assert "Online payment is not set up yet" in html
    assert client.get("/payments/demo/DEMO-1?back=/vendor/plan/callback").status_code == 404
