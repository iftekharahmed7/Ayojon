"""Vendor application and Module 1 feature 1: Vendor Profile & Package Management."""
import io
import os

from app.extensions import db
from app.models import AddOn, Package, PortfolioPhoto, VendorProfile

from .conftest import admin_login, apply_as_vendor, login, logout, register

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PACKAGE = {"name": "Evening Hall", "price": "1,80,000", "description": "Five hours",
           "inclusions": "Hall for 5 hours\n\n  Stage and sound  \nParking"}


def test_application_goes_pending_and_stays_hidden_until_approved(app, client, admin):
    vendor_id = apply_as_vendor(app, client)
    with app.app_context():
        profile = db.session.get(VendorProfile, vendor_id)
        assert profile.status == "pending" and profile.license_number == "TRAD/DSCC/1234/2026"

    # While pending: status page only, no dashboard, no packages.
    assert "Waiting for review" in client.get("/vendor/", follow_redirects=True).get_data(as_text=True)
    assert client.get("/vendor/dashboard").headers["Location"].endswith("/vendor/")
    assert client.post("/vendor/packages/new", data=PACKAGE).headers["Location"].endswith("/vendor/")
    with app.app_context():
        assert Package.query.count() == 0
    # The vendor can preview their own profile; nobody else can see it.
    assert client.get(f"/vendors/{vendor_id}").status_code == 200
    logout(client)
    assert client.get(f"/vendors/{vendor_id}").status_code == 404
    assert "Shapla Hall" not in client.get("/vendors").get_data(as_text=True)

    admin_login(client)
    client.post(f"/admin/vendors/{vendor_id}/approve")
    logout(client)
    assert "Shapla Hall" in client.get("/vendors").get_data(as_text=True)
    assert client.get(f"/vendors/{vendor_id}").status_code == 200


def test_application_form_validation(app, client):
    register(client, "vendor", "v@example.com")
    response = client.post("/vendor/apply/business", data={
        "business_name": "", "category_id": "999", "city": "Atlantis", "contact_phone": "abc"})
    page = response.get_data(as_text=True)
    for message in ("Enter your business name", "Choose a service category", "Choose your city", "valid phone number"):
        assert message in page
    # Step 3 cannot be reached before step 2.
    assert client.get("/vendor/apply/verify").headers["Location"].endswith("/vendor/apply/business")
    with app.app_context():
        assert VendorProfile.query.count() == 0


def test_verify_step_needs_licence_and_confirmation(app, client):
    register(client, "vendor", "v@example.com")
    from app.models import ServiceCategory
    with app.app_context():
        category_id = ServiceCategory.query.first().id
    client.post("/vendor/apply/business", data={"business_name": "Rupali", "category_id": str(category_id),
                                                "city": "Dhaka", "contact_phone": "01812345678"})
    response = client.post("/vendor/apply/verify", data={"license_number": "<script>", "confirm": ""})
    page = response.get_data(as_text=True)
    assert "trade licence" in page and "Please confirm" in page
    with app.app_context():
        assert VendorProfile.query.one().status == "draft"


def test_rejected_vendor_sees_reason_and_can_apply_again(app, client, admin):
    vendor_id = apply_as_vendor(app, client)
    logout(client)
    admin_login(client)
    # A reason is required.
    client.post(f"/admin/vendors/{vendor_id}/reject", data={"reason": ""})
    with app.app_context():
        assert db.session.get(VendorProfile, vendor_id).status == "pending"
    client.post(f"/admin/vendors/{vendor_id}/reject", data={"reason": "Licence number does not match."})
    logout(client)

    login(client, "vendor@example.com")
    page = client.get("/vendor/", follow_redirects=True).get_data(as_text=True)
    assert "Not approved" in page and "Licence number does not match." in page
    assert client.get("/vendor/apply/business").status_code == 200
    client.post("/vendor/apply/verify", data={"license_number": "TRAD/DSCC/9999/2026", "confirm": "1"})
    with app.app_context():
        profile = db.session.get(VendorProfile, vendor_id)
        assert profile.status == "pending" and profile.rejection_reason is None


def test_package_create_edit_delete(app, client, approved_vendor):
    assert client.get("/vendor/dashboard").status_code == 200
    client.post("/vendor/packages/new", data=PACKAGE)
    with app.app_context():
        package = Package.query.one()
        package_id = package.id
        assert package.name == "Evening Hall" and package.price == 180000
        # blank lines dropped, spaces trimmed, order kept
        assert [i.text for i in package.inclusions] == ["Hall for 5 hours", "Stage and sound", "Parking"]

    page = client.get(f"/vendors/{approved_vendor}").get_data(as_text=True)
    assert "Evening Hall" in page and "৳1,80,000" in page and "Stage and sound" in page

    client.post(f"/vendor/packages/{package_id}/edit", data={
        "name": "Evening Hall Plus", "price": "200000", "description": "", "inclusions": "Hall\nGenerator"})
    with app.app_context():
        package = db.session.get(Package, package_id)
        assert package.name == "Evening Hall Plus" and package.price == 200000
        assert [i.text for i in package.inclusions] == ["Hall", "Generator"]

    client.post(f"/vendor/packages/{package_id}/delete")
    with app.app_context():
        assert Package.query.count() == 0
    page = client.get(f"/vendors/{approved_vendor}").get_data(as_text=True)
    assert "<span>Evening Hall Plus</span>" not in page and "has not listed any packages" in page


def test_package_validation(app, client, approved_vendor):
    for bad in ({"price": "free"}, {"price": "-5"}, {"price": "0"}, {"inclusions": "   \n  "}, {"name": ""}):
        response = client.post("/vendor/packages/new", data={**PACKAGE, **bad})
        assert response.status_code == 200, bad      # form shown again with an error
    with app.app_context():
        assert Package.query.count() == 0


def test_vendor_cannot_touch_another_vendors_items(app, client, approved_vendor, admin):
    client.post("/vendor/packages/new", data=PACKAGE)
    client.post("/vendor/addons/new", data={"name": "Extra hour", "price": "20000"})
    with app.app_context():
        package_id, addon_id = Package.query.one().id, AddOn.query.one().id
    logout(client)

    other_id = apply_as_vendor(app, client, email="other@example.com", business="Other Hall")
    logout(client)
    admin_login(client)
    client.post(f"/admin/vendors/{other_id}/approve")
    logout(client)
    login(client, "other@example.com")

    assert client.get(f"/vendor/packages/{package_id}/edit").status_code == 404
    assert client.post(f"/vendor/packages/{package_id}/edit", data=PACKAGE).status_code == 404
    assert client.post(f"/vendor/packages/{package_id}/delete").status_code == 404
    assert client.post(f"/vendor/addons/{addon_id}/delete").status_code == 404
    with app.app_context():
        assert Package.query.count() == 1 and AddOn.query.count() == 1


def test_addon_create_edit_delete(app, client, approved_vendor):
    client.post("/vendor/addons/new", data={"name": "Extra hour", "price": "20000", "description": "Per hour"})
    with app.app_context():
        addon_id = AddOn.query.one().id
    client.post(f"/vendor/addons/{addon_id}/edit", data={"name": "Extra hour", "price": "25000"})
    with app.app_context():
        assert db.session.get(AddOn, addon_id).price == 25000
    assert "৳25,000" in client.get(f"/vendors/{approved_vendor}").get_data(as_text=True)
    client.post(f"/vendor/addons/{addon_id}/delete")
    with app.app_context():
        assert AddOn.query.count() == 0


def test_profile_edit(app, client, approved_vendor):
    with app.app_context():
        category_id = db.session.get(VendorProfile, approved_vendor).category_id
    client.post("/vendor/profile/edit", data={
        "business_name": "Shapla Convention Hall", "category_id": str(category_id), "city": "Sylhet",
        "contact_phone": "+8801912345678", "contact_email": "Hall@Example.com", "description": "Line one\nLine two"})
    with app.app_context():
        profile = db.session.get(VendorProfile, approved_vendor)
        assert (profile.business_name, profile.city) == ("Shapla Convention Hall", "Sylhet")
        assert profile.contact_phone == "01912345678" and profile.contact_email == "hall@example.com"
        assert profile.status == "approved" and profile.license_number == "TRAD/DSCC/1234/2026"
    bad = client.post("/vendor/profile/edit", data={
        "business_name": "X", "category_id": str(category_id), "city": "Sylhet",
        "contact_phone": "01912345678", "contact_email": "nope"})
    assert "valid email" in bad.get_data(as_text=True)


def _upload(client, *files):
    data = {"photos": [(io.BytesIO(content), name) for name, content in files]}
    return client.post("/vendor/photos/upload", data=data, content_type="multipart/form-data",
                       follow_redirects=True)


def test_photo_upload_checks_the_file_and_delete_removes_it(app, client, approved_vendor):
    folder = app.config["UPLOAD_FOLDER"]
    page = _upload(client, ("stage.png", PNG)).get_data(as_text=True)
    assert "1 photo added" in page
    with app.app_context():
        photo = PortfolioPhoto.query.one()
        photo_id, filename = photo.id, photo.filename
    assert filename.endswith(".png") and "stage" not in filename      # stored under a random name
    assert os.path.exists(os.path.join(folder, filename))
    assert client.get(f"/uploads/{filename}").status_code == 200

    # Wrong type, and a text file pretending to be an image, are both refused.
    assert "not a JPG, PNG or WEBP" in _upload(client, ("virus.exe", b"MZ")).get_data(as_text=True)
    assert "not a valid image" in _upload(client, ("fake.png", b"<script>alert(1)</script>")).get_data(as_text=True)
    assert "larger than" in _upload(client, ("big.png", PNG + b"0" * (5 * 1024 * 1024))).get_data(as_text=True)
    with app.app_context():
        assert PortfolioPhoto.query.count() == 1
    assert len(os.listdir(folder)) == 1

    client.post(f"/vendor/photos/{photo_id}/delete")
    with app.app_context():
        assert PortfolioPhoto.query.count() == 0
    assert os.listdir(folder) == []


def test_photo_limit(app, client, approved_vendor):
    app.config["MAX_PORTFOLIO_PHOTOS"] = 2
    _upload(client, ("a.png", PNG), ("b.png", PNG))
    page = _upload(client, ("c.png", PNG)).get_data(as_text=True)
    assert "up to 2 photos" in page
    with app.app_context():
        assert PortfolioPhoto.query.count() == 2


def test_deleting_the_profile_removes_everything_but_keeps_the_login(app, client, approved_vendor):
    client.post("/vendor/packages/new", data=PACKAGE)
    client.post("/vendor/addons/new", data={"name": "Extra hour", "price": "20000"})
    _upload(client, ("stage.png", PNG))
    response = client.post("/vendor/profile/delete")
    assert response.headers["Location"].endswith("/vendor/")
    with app.app_context():
        assert VendorProfile.query.count() == 0 and Package.query.count() == 0
        assert AddOn.query.count() == 0 and PortfolioPhoto.query.count() == 0
    assert os.listdir(app.config["UPLOAD_FOLDER"]) == []
    assert client.get(f"/vendors/{approved_vendor}").status_code == 404
    # Still logged in, sent back to the application form.
    assert client.get("/vendor/", follow_redirects=True).status_code == 200
    assert client.get("/vendor/apply/business").status_code == 200
