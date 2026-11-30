"""REST API: login token, Feature 01 (vendor) and Feature 02 (wedding project + checklist)."""
import io
from datetime import timedelta

from app.extensions import db
from app.models import AddOn, ChecklistTask, Package, PortfolioPhoto, User, VendorProfile, WeddingProject
from app.utils import today_bd

from .conftest import PASSWORD, apply_as_vendor, logout, make_couple, register

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PACKAGE = {"name": "Evening Hall", "price": 180000, "description": "Five hours",
           "inclusions": ["Hall for 5 hours", "Stage and sound", "Parking"]}


def token_for(client, email):
    response = client.post("/api/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.get_json()
    return {"Authorization": "Bearer " + response.get_json()["token"]}


def vendor_headers(client, approved_vendor):
    logout(client)                      # the API must work without the browser session
    return token_for(client, "vendor@example.com")


def couple_headers(client, with_project=True):
    if with_project:
        make_couple(client)
    else:
        register(client, "couple", "couple@example.com", name="Nusrat Jahan")
    logout(client)
    return token_for(client, "couple@example.com")


# ----- login and access ------------------------------------------------------
def test_login_returns_token_and_rejects_bad_input(client):
    register(client, "couple", "couple@example.com")
    logout(client)
    body = client.post("/api/login", json={"email": "COUPLE@example.com", "password": PASSWORD}).get_json()
    assert body["user"]["role"] == "couple" and len(body["token"]) > 20
    assert client.post("/api/login", json={"email": "couple@example.com", "password": "wrong"}).status_code == 401
    assert client.post("/api/login", json={"email": "nobody@example.com", "password": PASSWORD}).status_code == 401
    assert client.post("/api/login", data="not json").status_code == 400
    assert client.post("/api/login", json=["a"]).status_code == 400


def test_api_needs_a_valid_token_and_the_right_role(app, client, approved_vendor):
    logout(client)
    for method, url in [("get", "/api/vendor/profile"), ("get", "/api/project"), ("get", "/api/checklist"),
                        ("post", "/api/vendor/packages"), ("delete", "/api/vendor/packages/1")]:
        response = getattr(client, method)(url)
        assert response.status_code == 401 and "error" in response.get_json(), url
    bad = {"Authorization": "Bearer made-up-token"}
    assert client.get("/api/vendor/profile", headers=bad).status_code == 401

    vendor = token_for(client, "vendor@example.com")
    assert client.get("/api/project", headers=vendor).status_code == 403        # vendor on a couple endpoint
    couple = couple_headers(client)
    assert client.get("/api/vendor/profile", headers=couple).status_code == 403  # couple on a vendor endpoint

    # A browser session alone is not enough (so the API cannot be driven by another website).
    make_couple(client, email="second@example.com")
    assert client.get("/api/project").status_code == 401

    # A deactivated account's token stops working.
    with app.app_context():
        User.query.filter_by(email="vendor@example.com").one().active = False
        db.session.commit()
    assert client.get("/api/vendor/profile", headers=vendor).status_code == 401


def test_unapproved_vendor_is_refused(app, client):
    apply_as_vendor(app, client)
    logout(client)
    headers = token_for(client, "vendor@example.com")
    response = client.get("/api/vendor/profile", headers=headers)
    assert response.status_code == 403 and "approved" in response.get_json()["error"]


def test_api_errors_are_json(client):
    response = client.get("/api/no-such-endpoint")
    assert response.status_code == 404 and response.is_json
    response = client.get("/api/login")
    assert response.status_code == 405 and response.is_json
    assert not client.get("/no-such-page").is_json            # the website still gets HTML pages


# ----- Feature 01 ----------------------------------------------------------------
def test_vendor_profile_get_and_update(app, client, approved_vendor):
    headers = vendor_headers(client, approved_vendor)
    profile = client.get("/api/vendor/profile", headers=headers).get_json()
    assert profile["business_name"] == "Shapla Hall" and profile["status"] == "approved"
    assert profile["packages"] == [] and "license_number" not in profile

    update = {"business_name": "Shapla Convention Hall", "category_id": profile["category_id"], "city": "Sylhet",
              "contact_phone": "+8801912345678", "contact_email": "Hall@Example.com", "description": "Big hall"}
    body = client.put("/api/vendor/profile", headers=headers, json=update).get_json()
    assert body["profile"]["city"] == "Sylhet" and body["profile"]["contact_phone"] == "01912345678"
    with app.app_context():
        saved = db.session.get(VendorProfile, approved_vendor)
        assert saved.business_name == "Shapla Convention Hall" and saved.contact_email == "hall@example.com"
        assert saved.status == "approved"

    response = client.put("/api/vendor/profile", headers=headers, json={**update, "city": "Atlantis", "contact_phone": "1"})
    assert response.status_code == 400 and set(response.get_json()["errors"]) == {"city", "contact_phone"}
    assert client.put("/api/vendor/profile", headers=headers, data="x").status_code == 400


def test_package_endpoints(app, client, approved_vendor):
    headers = vendor_headers(client, approved_vendor)
    response = client.post("/api/vendor/packages", headers=headers, json=PACKAGE)
    assert response.status_code == 201
    package = response.get_json()["package"]
    assert package["price"] == 180000 and package["inclusions"] == PACKAGE["inclusions"]
    url = f"/api/vendor/packages/{package['id']}"

    assert client.get(url, headers=headers).get_json()["name"] == "Evening Hall"
    assert len(client.get("/api/vendor/packages", headers=headers).get_json()["packages"]) == 1

    body = client.put(url, headers=headers, json={"name": "Evening Plus", "price": "2,00,000",
                                                  "inclusions": ["Hall", "Generator"]}).get_json()
    assert body["package"]["price"] == 200000 and body["package"]["inclusions"] == ["Hall", "Generator"]

    for bad in ({"price": "free"}, {"price": -5}, {"inclusions": []}, {"name": ""}, {"price": None}, {"price": True}):
        response = client.post("/api/vendor/packages", headers=headers, json={**PACKAGE, **bad})
        assert response.status_code == 400 and response.get_json()["errors"], bad
    with app.app_context():
        assert Package.query.count() == 1

    assert client.delete(url, headers=headers).status_code == 200
    assert client.get(url, headers=headers).status_code == 404
    assert client.delete(url, headers=headers).status_code == 404


def test_addon_endpoints(app, client, approved_vendor):
    headers = vendor_headers(client, approved_vendor)
    response = client.post("/api/vendor/addons", headers=headers, json={"name": "Extra hour", "price": 20000})
    assert response.status_code == 201
    addon_id = response.get_json()["addon"]["id"]
    body = client.put(f"/api/vendor/addons/{addon_id}", headers=headers,
                      json={"name": "Extra hour", "price": 25000, "description": "Per hour"}).get_json()
    assert body["addon"]["price"] == 25000
    assert client.get("/api/vendor/addons", headers=headers).get_json()["addons"][0]["description"] == "Per hour"
    assert client.post("/api/vendor/addons", headers=headers, json={"name": "", "price": 0}).status_code == 400
    assert client.delete(f"/api/vendor/addons/{addon_id}", headers=headers).status_code == 200
    with app.app_context():
        assert AddOn.query.count() == 0


def test_photo_upload_and_delete(app, client, approved_vendor):
    headers = vendor_headers(client, approved_vendor)
    response = client.post("/api/vendor/photos", headers=headers, content_type="multipart/form-data",
                           data={"photo": (io.BytesIO(PNG), "stage.png")})
    assert response.status_code == 201
    photo = response.get_json()["photo"]
    assert client.get(photo["url"]).status_code == 200
    for data in ({}, {"photo": (io.BytesIO(b"hello"), "fake.png")}, {"photo": (io.BytesIO(b"MZ"), "virus.exe")}):
        response = client.post("/api/vendor/photos", headers=headers, content_type="multipart/form-data", data=data)
        assert response.status_code == 400
    assert client.delete(f"/api/vendor/photos/{photo['id']}", headers=headers).status_code == 200
    assert client.delete(f"/api/vendor/photos/{photo['id']}", headers=headers).status_code == 404
    with app.app_context():
        assert PortfolioPhoto.query.count() == 0


def test_vendor_cannot_reach_another_vendors_items(app, client, approved_vendor, admin):
    headers = vendor_headers(client, approved_vendor)
    package_id = client.post("/api/vendor/packages", headers=headers, json=PACKAGE).get_json()["package"]["id"]
    addon_id = client.post("/api/vendor/addons", headers=headers, json={"name": "Extra", "price": 5}).get_json()["addon"]["id"]

    from .conftest import admin_login
    other_id = apply_as_vendor(app, client, email="other@example.com", business="Other Hall")
    logout(client)
    admin_login(client)
    client.post(f"/admin/vendors/{other_id}/approve")
    logout(client)
    other = token_for(client, "other@example.com")
    assert client.get(f"/api/vendor/packages/{package_id}", headers=other).status_code == 404
    assert client.put(f"/api/vendor/packages/{package_id}", headers=other, json=PACKAGE).status_code == 404
    assert client.delete(f"/api/vendor/packages/{package_id}", headers=other).status_code == 404
    assert client.delete(f"/api/vendor/addons/{addon_id}", headers=other).status_code == 404
    with app.app_context():
        assert Package.query.count() == 1 and AddOn.query.count() == 1


def test_delete_vendor_profile(app, client, approved_vendor):
    headers = vendor_headers(client, approved_vendor)
    client.post("/api/vendor/packages", headers=headers, json=PACKAGE)
    assert client.delete("/api/vendor/profile", headers=headers).status_code == 200
    with app.app_context():
        assert VendorProfile.query.count() == 0 and Package.query.count() == 0
        assert User.query.filter_by(email="vendor@example.com").count() == 1
    assert client.get("/api/vendor/profile", headers=headers).status_code == 403


# ----- Feature 02 ----------------------------------------------------------------
def test_project_create_get_update(app, client):
    headers = couple_headers(client, with_project=False)
    assert client.get("/api/project", headers=headers).status_code == 404
    assert client.get("/api/checklist", headers=headers).status_code == 404

    wedding = today_bd() + timedelta(days=200)
    data = {"title": "Our wedding", "wedding_date": wedding.isoformat(), "city": "Dhaka",
            "expected_guest_count": 300, "total_budget": 800000, "tradition": "muslim"}
    for bad in ({"wedding_date": "2020-01-01"}, {"city": "Atlantis"}, {"expected_guest_count": 0},
                {"total_budget": "abc"}, {"tradition": "martian"}):
        response = client.post("/api/project", headers=headers, json={**data, **bad})
        assert response.status_code == 400 and list(response.get_json()["errors"]) == list(bad), bad

    response = client.post("/api/project", headers=headers, json=data)
    assert response.status_code == 201
    body = response.get_json()
    assert body["project"]["days_left"] == 200 and body["project"]["total_budget"] == 800000
    assert body["checklist"]["total"] > 10 and body["checklist"]["done"] == 0
    with app.app_context():
        for task in ChecklistTask.query.all():
            assert task.is_auto and task.due_date == wedding - timedelta(days=task.days_before)
    assert client.post("/api/project", headers=headers, json=data).status_code == 409      # only one project

    assert client.get("/api/project", headers=headers).get_json()["project"]["title"] == "Our wedding"

    new_date = wedding + timedelta(days=30)
    body = client.put("/api/project", headers=headers, json={**data, "wedding_date": new_date.isoformat(),
                                                             "city": "Sylhet"}).get_json()
    assert body["project"]["city"] == "Sylhet" and body["deadlines_moved"] == body_total(client, headers)
    with app.app_context():
        assert WeddingProject.query.one().wedding_date == new_date
        for task in ChecklistTask.query.all():
            assert task.due_date == new_date - timedelta(days=task.days_before)


def body_total(client, headers):
    return client.get("/api/checklist", headers=headers).get_json()["progress"]["total"]


def test_checklist_endpoints(app, client):
    headers = couple_headers(client)
    body = client.get("/api/checklist", headers=headers).get_json()
    total = body["progress"]["total"]
    dates = [task["due_date"] for task in body["tasks"]]
    assert total == len(body["tasks"]) > 10 and dates == sorted(dates)

    response = client.post("/api/checklist", headers=headers, json={"title": "Book the band", "due_date": "2027-01-15"})
    assert response.status_code == 201
    task = response.get_json()["task"]
    assert task["is_auto"] is False and response.get_json()["progress"]["total"] == total + 1
    assert client.post("/api/checklist", headers=headers, json={"title": "No date"}).get_json()["task"]["due_date"] is None
    assert client.post("/api/checklist", headers=headers, json={"title": ""}).status_code == 400
    assert client.post("/api/checklist", headers=headers, json={"title": "x", "due_date": "soon"}).status_code == 400

    url = f"/api/checklist/{task['id']}"
    body = client.patch(url + "/toggle", headers=headers).get_json()
    assert body["task"]["is_done"] is True and body["progress"]["done"] == 1
    body = client.patch(url + "/toggle", headers=headers).get_json()
    assert body["task"]["is_done"] is False and body["progress"]["done"] == 0

    body = client.put(url, headers=headers, json={"title": "Book the live band", "due_date": "2027-02-01"}).get_json()
    assert body["task"]["title"] == "Book the live band" and body["task"]["due_date"] == "2027-02-01"

    assert client.delete(url, headers=headers).get_json()["progress"]["total"] == total + 1
    assert client.delete(url, headers=headers).status_code == 404
    assert client.patch(url + "/toggle", headers=headers).status_code == 404


def test_couple_cannot_reach_another_couples_tasks(app, client):
    headers = couple_headers(client)
    task_id = client.get("/api/checklist", headers=headers).get_json()["tasks"][0]["id"]
    make_couple(client, email="other@example.com")
    logout(client)
    other = token_for(client, "other@example.com")
    assert client.patch(f"/api/checklist/{task_id}/toggle", headers=other).status_code == 404
    assert client.put(f"/api/checklist/{task_id}", headers=other, json={"title": "Hacked"}).status_code == 404
    assert client.delete(f"/api/checklist/{task_id}", headers=other).status_code == 404
    with app.app_context():
        task = db.session.get(ChecklistTask, task_id)
        assert task is not None and not task.is_done and task.title != "Hacked"


def test_web_forms_still_need_csrf_but_api_does_not(tmp_path):
    from app import create_app
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                      "UPLOAD_FOLDER": str(tmp_path), "SECRET_KEY": "test", "IS_PRODUCTION": False})
    with app.app_context():
        db.create_all()
    client = app.test_client()
    assert client.post("/login", data={"email": "a@example.com", "password": "x"}).status_code == 400
    assert client.post("/api/login", json={"email": "a@example.com", "password": "x"}).status_code == 401
