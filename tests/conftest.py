"""Shared test setup. Each test gets a fresh in-memory database with the base seed data."""
from datetime import timedelta

import pytest

from app import create_app
from app.extensions import db
from app.models import ServiceCategory, VendorProfile
from app.seed import create_admin, seed_base
from app.utils import today_bd

PASSWORD = "test-password-123"


@pytest.fixture
def app(tmp_path):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "WTF_CSRF_ENABLED": False,
        "UPLOAD_FOLDER": str(uploads),
        "SECRET_KEY": "test",
        "IS_PRODUCTION": False,
        # Module 3: wait for background jobs (emails, calendar) and do not start the daily reminders.
        "BACKGROUND_TASKS": False,
        "AUTO_DAILY_REMINDERS": False,
    })
    with app.app_context():
        db.create_all()
        seed_base()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


# ----- helpers used by the tests -------------------------------------------
def register(client, role, email, name="Test User", phone="01712345678", password=PASSWORD):
    return client.post(f"/register/{role}", data={
        "name": name, "email": email, "phone": phone,
        "password": password, "confirm_password": password,
    })


def login(client, email, password=PASSWORD, **extra):
    return client.post("/login", data={"email": email, "password": password, **extra})


def logout(client):
    return client.post("/logout")


def admin_login(client, email="admin@example.com", password=PASSWORD):
    return client.post("/admin/login", data={"email": email, "password": password})


def project_data(**overrides):
    data = {
        "title": "Test wedding",
        "wedding_date": (today_bd() + timedelta(days=200)).isoformat(),
        "city": "Dhaka", "expected_guest_count": "300",
        "total_budget": "800000", "tradition": "muslim",
    }
    data.update(overrides)
    return data


def make_couple(client, email="couple@example.com", **project_overrides):
    """Register a couple, create their wedding project and leave them logged in."""
    register(client, "couple", email, name="Nusrat Jahan")
    return client.post("/couple/project/new", data=project_data(**project_overrides))


def apply_as_vendor(app, client, email="vendor@example.com", business="Shapla Hall"):
    """Register a vendor and submit the application. Leaves the vendor logged in.
    Returns the vendor profile id."""
    register(client, "vendor", email, name="Rafiq Hasan")
    with app.app_context():
        category_id = ServiceCategory.query.filter_by(name="Venue").one().id
    client.post("/vendor/apply/business", data={
        "business_name": business, "category_id": str(category_id),
        "city": "Dhaka", "contact_phone": "01812345678",
    })
    client.post("/vendor/apply/verify", data={"license_number": "TRAD/DSCC/1234/2026", "confirm": "1"})
    with app.app_context():
        return VendorProfile.query.filter_by(business_name=business).one().id


@pytest.fixture
def admin(app):
    with app.app_context():
        user, _created = create_admin("Admin", "admin@example.com", PASSWORD)
        return user.id


@pytest.fixture
def approved_vendor(app, client, admin):
    """A logged-in vendor whose application an admin has approved. Returns the profile id."""
    vendor_id = apply_as_vendor(app, client)
    logout(client)
    admin_login(client)
    client.post(f"/admin/vendors/{vendor_id}/approve")
    logout(client)
    login(client, "vendor@example.com")
    return vendor_id
