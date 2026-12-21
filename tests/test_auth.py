"""Common workflow 1 (registration, login, logout) and role separation."""
import pytest

from app import create_app
from app.extensions import db
from app.models import User

from .conftest import PASSWORD, admin_login, login, logout, make_couple, register


def test_couple_registration_logs_in_and_goes_to_project_setup(app, client):
    response = register(client, "couple", "New.Couple@Example.com")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/couple/project/new")
    with app.app_context():
        user = User.query.one()
        assert user.email == "new.couple@example.com"       # stored in lower case
        assert user.role == "couple"
        assert user.password_hash != PASSWORD and user.check_password(PASSWORD)
    assert client.get("/couple/project/new").status_code == 200  # already logged in


def test_vendor_registration_goes_to_business_step(client):
    response = register(client, "vendor", "v@example.com")
    assert response.headers["Location"].endswith("/vendor/apply/business")


def test_unknown_role_cannot_register(client):
    assert register(client, "admin", "x@example.com").status_code == 404


@pytest.mark.parametrize("field, value, message", [
    ("email", "not-an-email", "valid email"),
    ("phone", "12345", "valid phone number"),
    ("password", "short", "at least 8 characters"),
    ("name", "", "full name"),
])
def test_registration_rejects_bad_input(app, client, field, value, message):
    data = {"name": "Test User", "email": "a@example.com", "phone": "01712345678",
            "password": PASSWORD, "confirm_password": PASSWORD}
    data[field] = value
    if field == "password":
        data["confirm_password"] = value
    response = client.post("/register/couple", data=data)
    assert response.status_code == 200
    assert message in response.get_data(as_text=True)
    with app.app_context():
        assert User.query.count() == 0


def test_registration_rejects_mismatched_passwords_and_duplicate_email(app, client):
    response = client.post("/register/couple", data={
        "name": "Test User", "email": "a@example.com", "phone": "01712345678",
        "password": PASSWORD, "confirm_password": PASSWORD + "x"})
    assert "do not match" in response.get_data(as_text=True)

    register(client, "couple", "a@example.com")
    logout(client)
    response = register(client, "vendor", "A@example.com")
    assert "already registered" in response.get_data(as_text=True)
    with app.app_context():
        assert User.query.count() == 1


def test_login_and_logout(client):
    make_couple(client)
    logout(client)
    assert client.get("/couple/").status_code == 302          # logged out

    wrong = login(client, "couple@example.com", "wrong-password")
    assert "Invalid email or password" in wrong.get_data(as_text=True)
    unknown = login(client, "nobody@example.com")
    assert "Invalid email or password" in unknown.get_data(as_text=True)

    response = login(client, "couple@example.com")
    assert response.headers["Location"].endswith("/couple/")
    assert client.get("/couple/").status_code == 200

    assert client.get("/logout").status_code == 405           # logout only by POST
    logout(client)
    assert client.get("/couple/").status_code == 302


def test_login_only_redirects_to_pages_on_this_site(client):
    make_couple(client)
    logout(client)
    response = login(client, "couple@example.com", next="/couple/guests")
    assert response.headers["Location"] == "/couple/guests"
    logout(client)
    for bad in ("//evil.example.com", "https://evil.example.com/", "/\\evil.example.com"):
        response = login(client, "couple@example.com", next=bad)
        assert response.headers["Location"] == "/couple/", bad
        logout(client)


def test_each_role_only_reaches_its_own_pages(app, client, admin):
    # Not logged in: every private area sends you to a login page.
    for url in ("/couple/", "/vendor/dashboard", "/admin/", "/couple/guests", "/admin/settings"):
        response = client.get(url)
        assert response.status_code == 302 and "/login" in response.headers["Location"], url

    make_couple(client)
    assert client.get("/vendor/dashboard").status_code == 403
    assert client.get("/admin/").status_code == 403
    assert client.post("/admin/categories/add", data={"name": "Hack"}).status_code == 403
    logout(client)

    register(client, "vendor", "v@example.com")
    assert client.get("/couple/").status_code == 403
    assert client.get("/admin/vendors").status_code == 403
    logout(client)

    admin_login(client)
    assert client.get("/admin/").status_code == 200
    assert client.get("/couple/").status_code == 403
    assert client.get("/vendor/dashboard").status_code == 403


def test_admin_and_public_logins_are_separate(client, admin):
    make_couple(client)
    logout(client)
    # An admin cannot use the public login page, a couple cannot use the admin one.
    assert "Invalid email or password" in login(client, "admin@example.com").get_data(as_text=True)
    assert "Invalid email or password" in admin_login(client, "couple@example.com").get_data(as_text=True)
    assert admin_login(client).headers["Location"].endswith("/admin/")


def test_deactivated_account_is_logged_out_and_cannot_log_in(app, client, admin):
    make_couple(client)
    with app.app_context():
        user = User.query.filter_by(email="couple@example.com").one()
        user.active = False
        db.session.commit()
    assert client.get("/couple/").status_code == 302          # kicked out on the next request
    assert "deactivated" in login(client, "couple@example.com").get_data(as_text=True)


def test_forms_are_rejected_without_a_csrf_token(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                      "UPLOAD_FOLDER": str(tmp_path), "SECRET_KEY": "test", "IS_PRODUCTION": False})
    with app.app_context():
        db.create_all()
    client = app.test_client()
    response = client.post("/login", data={"email": "a@example.com", "password": "x"})
    assert response.status_code == 400
    # The login page carries a token in the form and in the HTMX header.
    page = client.get("/login").get_data(as_text=True)
    assert 'name="csrf_token"' in page and "X-CSRFToken" in page


def test_production_refuses_the_default_secret_key(tmp_path):
    with pytest.raises(RuntimeError):
        create_app({"IS_PRODUCTION": True, "SECRET_KEY": "dev-secret-change-me",
                    "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "UPLOAD_FOLDER": str(tmp_path)})


def test_public_pages_load(client):
    for url in ("/", "/vendors", "/login", "/register", "/register/couple", "/register/vendor", "/admin/login"):
        assert client.get(url).status_code == 200, url
    assert client.get("/no-such-page").status_code == 404


def test_logout_also_ends_keep_me_logged_in(client):
    make_couple(client)
    logout(client)
    login(client, "couple@example.com", remember="on")       # "Keep me logged in on this device"
    assert client.get("/couple/").status_code == 200

    logout(client)
    assert client.get_cookie("remember_token") is None          # the browser forgets the login
    assert client.get("/couple/").status_code == 302           # and the next page is logged out
