"""Common workflow 2: role management and the admin panel."""
from datetime import timedelta
from decimal import Decimal

from app.extensions import db
from app.models import (ActivityLog, CeremonyTemplate, ChecklistTask, ChecklistTemplate, ServiceCategory,
                        Setting, User, VendorProfile)
from app.utils import format_bdt, get_setting, normalise_phone, parse_money, today_bd

from .conftest import admin_login, apply_as_vendor, login, logout, make_couple, register


def test_admin_reviews_and_approves_an_application(app, client, admin):
    vendor_id = apply_as_vendor(app, client)
    logout(client)
    admin_login(client)

    assert "Shapla Hall" in client.get("/admin/").get_data(as_text=True)
    assert "Shapla Hall" in client.get("/admin/vendors").get_data(as_text=True)          # waiting list
    assert "Shapla Hall" not in client.get("/admin/vendors?status=approved").get_data(as_text=True)
    detail = client.get(f"/admin/vendors/{vendor_id}").get_data(as_text=True)
    for submitted in ("TRAD/DSCC/1234/2026", "Venue", "Dhaka", "01812345678", "vendor@example.com"):
        assert submitted in detail

    client.post(f"/admin/vendors/{vendor_id}/approve")
    with app.app_context():
        profile = db.session.get(VendorProfile, vendor_id)
        assert profile.status == "approved" and profile.reviewed_by_id == admin and profile.reviewed_at
    assert "Shapla Hall" in client.get("/admin/vendors?status=approved").get_data(as_text=True)

    # Approval can be taken away again, with a reason.
    client.post(f"/admin/vendors/{vendor_id}/reject", data={"reason": "Licence expired."})
    with app.app_context():
        assert db.session.get(VendorProfile, vendor_id).status == "rejected"
    logout(client)
    assert "Shapla Hall" not in client.get("/vendors").get_data(as_text=True)


def test_categories_add_rename_and_switch_off(app, client, admin):
    admin_login(client)
    client.post("/admin/categories/add", data={"name": "Transport"})
    client.post("/admin/categories/add", data={"name": "transport"})        # duplicate, any letter case
    client.post("/admin/categories/add", data={"name": ""})
    with app.app_context():
        assert ServiceCategory.query.filter(ServiceCategory.name.ilike("transport")).count() == 1
        category_id = ServiceCategory.query.filter_by(name="Transport").one().id

    client.post(f"/admin/categories/{category_id}/rename", data={"name": "Venue"})      # name already taken
    client.post(f"/admin/categories/{category_id}/rename", data={"name": "Transport & Cars"})
    with app.app_context():
        assert db.session.get(ServiceCategory, category_id).name == "Transport & Cars"

    client.post(f"/admin/categories/{category_id}/toggle")
    with app.app_context():
        assert db.session.get(ServiceCategory, category_id).active is False
    logout(client)

    # A switched-off category is not offered to new vendors and cannot be chosen.
    register(client, "vendor", "v@example.com")
    assert "Transport &amp; Cars" not in client.get("/vendor/apply/business").get_data(as_text=True)
    client.post("/vendor/apply/business", data={"business_name": "Cars BD", "category_id": str(category_id),
                                                "city": "Dhaka", "contact_phone": "01812345678"})
    with app.app_context():
        assert VendorProfile.query.count() == 0


def test_checklist_templates_shape_new_projects(app, client, admin):
    admin_login(client)
    client.post("/admin/templates/checklist/new", data={
        "title": "Book the horse carriage", "days_before": "40", "tradition": "", "active": "1"})
    client.post("/admin/templates/checklist/new", data={
        "title": "Switched off task", "days_before": "40", "tradition": ""})            # not active
    client.post("/admin/templates/checklist/new", data={"title": "x", "days_before": "-3"})  # invalid
    with app.app_context():
        assert ChecklistTemplate.query.filter_by(title="x").count() == 0
        first = ChecklistTemplate.query.filter_by(title="Agree the total budget with both families").one()
        first_id = first.id
    client.post(f"/admin/templates/checklist/{first_id}/edit", data={
        "title": "Agree the budget", "days_before": "150", "tradition": "", "active": "1"})
    with app.app_context():
        kazi_id = ChecklistTemplate.query.filter_by(title="Book the kazi for the nikah").one().id
    client.post(f"/admin/templates/checklist/{kazi_id}/delete")
    assert client.get("/admin/templates").status_code == 200
    logout(client)

    make_couple(client)
    wedding = today_bd() + timedelta(days=200)
    with app.app_context():
        tasks = {t.title: t for t in ChecklistTask.query.all()}
        assert tasks["Book the horse carriage"].due_date == wedding - timedelta(days=40)
        assert tasks["Agree the budget"].due_date == wedding - timedelta(days=150)
        assert "Switched off task" not in tasks and "Book the kazi for the nikah" not in tasks


def test_ceremony_templates_can_be_managed(app, client, admin):
    admin_login(client)
    client.post("/admin/templates/ceremony/new", data={
        "name": "Sangeet", "description": "Music night", "offset_days": "-4", "default_time": "20:00", "active": "1"})
    client.post("/admin/templates/ceremony/new", data={"name": "Bad", "offset_days": "abc"})
    with app.app_context():
        sangeet = CeremonyTemplate.query.filter_by(name="Sangeet").one()
        assert sangeet.offset_days == -4 and not sangeet.is_core and sangeet.active
        assert CeremonyTemplate.query.filter_by(name="Bad").count() == 0
        sangeet_id = sangeet.id
    client.post(f"/admin/templates/ceremony/{sangeet_id}/edit", data={
        "name": "Sangeet Night", "description": "", "offset_days": "-5", "default_time": "", "is_core": "1"})
    with app.app_context():
        sangeet = db.session.get(CeremonyTemplate, sangeet_id)
        assert (sangeet.name, sangeet.offset_days, sangeet.default_time) == ("Sangeet Night", -5, None)
        assert sangeet.is_core and not sangeet.active
    logout(client)
    make_couple(client)
    assert "Sangeet Night" not in client.get("/couple/timeline").get_data(as_text=True)   # switched off
    logout(client)
    admin_login(client)
    client.post(f"/admin/templates/ceremony/{sangeet_id}/delete")
    with app.app_context():
        assert db.session.get(CeremonyTemplate, sangeet_id) is None


def test_settings_are_validated_and_saved(app, client, admin):
    admin_login(client)
    page = client.get("/admin/settings").get_data(as_text=True)
    assert 'value="10"' in page                                     # default commission rate
    good = {"commission_rate": "12.5", "plan_price_standard": "2,000", "plan_price_premium": "4500",
            "support_email": "Help@Ayojon.test"}
    for bad in ({"commission_rate": "80"}, {"commission_rate": "-1"}, {"plan_price_standard": "abc"},
                {"support_email": "nope"}):
        assert client.post("/admin/settings", data={**good, **bad}).status_code == 200
    with app.app_context():
        assert get_setting("commission_rate") == "10"
    client.post("/admin/settings", data=good)
    with app.app_context():
        assert get_setting("commission_rate") == "12.5" and get_setting("plan_price_standard") == "2000"
        assert get_setting("support_email") == "help@ayojon.test"
        assert Setting.query.count() == 4


def test_admin_can_deactivate_users_but_not_admins(app, client, admin):
    make_couple(client)
    logout(client)
    admin_login(client)
    with app.app_context():
        couple_id = User.query.filter_by(role="couple").one().id
    assert "couple@example.com" in client.get("/admin/users").get_data(as_text=True)
    assert "couple@example.com" not in client.get("/admin/users?role=vendor").get_data(as_text=True)

    client.post(f"/admin/users/{couple_id}/toggle")
    assert client.post(f"/admin/users/{admin}/toggle").status_code == 403
    with app.app_context():
        assert db.session.get(User, couple_id).active is False and db.session.get(User, admin).active
    logout(client)
    assert "deactivated" in login(client, "couple@example.com").get_data(as_text=True)

    admin_login(client)
    client.post(f"/admin/users/{couple_id}/toggle")
    logout(client)
    assert login(client, "couple@example.com").status_code == 302


def test_activity_log_records_what_happened(app, client, admin):
    vendor_id = apply_as_vendor(app, client)
    logout(client)
    make_couple(client)
    logout(client)
    admin_login(client)
    client.post(f"/admin/vendors/{vendor_id}/approve")
    with app.app_context():
        actions = {log.action for log in ActivityLog.query.all()}
    assert {"user.registered", "vendor.submitted", "project.created", "admin.login", "vendor.approved"} <= actions
    page = client.get("/admin/activity").get_data(as_text=True)
    assert "vendor.approved" in page and "Shapla Hall" in page


def test_formatting_and_parsing_helpers():
    assert format_bdt(800000) == "৳8,00,000"
    assert format_bdt(Decimal("12500000")) == "৳1,25,00,000"
    assert format_bdt(950) == "৳950" and format_bdt(Decimal("1234.50")) == "৳1,234.50"
    assert format_bdt(None) == "-"

    assert normalise_phone("+880 1712-345678") == "01712345678"
    assert normalise_phone("8801712345678") == "01712345678"
    assert normalise_phone("01712345678") == "01712345678"
    assert normalise_phone("+44 20 7946 0958") == "+442079460958"
    for bad in ("", "12345", "0171234567", "phone", "01112345678"):
        assert normalise_phone(bad) is None, bad

    assert parse_money("8,00,000") == Decimal("800000.00")
    for bad in ("", "abc", "0", "-5", "NaN", "Infinity", "1e400"):
        assert parse_money(bad) is None, bad
