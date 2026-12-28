"""flask demo-photos: free photos for the home page and the demo vendors (nothing is downloaded here)."""
import pytest
import requests

from app.extensions import db
from app.models import PortfolioPhoto, User, VendorProfile
from app.seed import seed_base, seed_demo
from app.services import demo_photos

JPG = b"\xff\xd8\xff\xe0" + b"0" * 50


@pytest.fixture
def demo(app, tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    with app.app_context():
        seed_base()
        seed_demo()


def vendor(email):
    return VendorProfile.query.join(User, VendorProfile.user_id == User.id).filter(User.email == email).one()


def test_photos_go_on_the_home_page_and_the_vendor_cards(app, client, demo, monkeypatch):
    monkeypatch.setattr(demo_photos, "download", lambda *_: JPG)
    with app.app_context():
        on_home, added, kept, failed = demo_photos.add_demo_photos()
        assert (on_home, len(added), kept, failed) == (15, len(demo_photos.VENDOR_PHOTOS), [], [])
    home = client.get("/").get_data(as_text=True)
    assert "img/home-wedding.jpg" in home and home.count("/uploads/site-") == 4
    assert "[ no photo yet ]" not in client.get("/vendors").get_data(as_text=True)
    assert client.get("/uploads/site-catering.jpg").data == JPG


def test_running_twice_adds_nothing_and_own_photos_are_kept(app, demo, monkeypatch):
    monkeypatch.setattr(demo_photos, "download", lambda *_: JPG)
    with app.app_context():
        db.session.add(PortfolioPhoto(vendor=vendor("shapla@ayojon.test"), filename="mine.jpg"))
        db.session.commit()
        _home, _added, kept, _failed = demo_photos.add_demo_photos()
        assert kept == ["Shapla Convention Hall"]
        count = PortfolioPhoto.query.count()
        assert demo_photos.add_demo_photos()[1] == []
        assert PortfolioPhoto.query.count() == count
        assert [p.filename for p in vendor("shapla@ayojon.test").photos] == ["mine.jpg"]


def test_no_internet_changes_nothing(app, client, demo, monkeypatch):
    def offline(*_):
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(demo_photos, "download", offline)
    with app.app_context():
        on_home, added, _kept, failed = demo_photos.add_demo_photos()
        assert on_home == 0 and added == [] and failed
        assert PortfolioPhoto.query.count() == 0
    assert client.get("/").status_code == 200


def test_a_web_page_instead_of_a_photo_is_refused(app, demo, monkeypatch):
    monkeypatch.setattr(demo_photos, "download", lambda *_: b"<html>blocked</html>")
    with app.app_context():
        assert demo_photos.add_demo_photos()[1] == []
        assert demo_photos.site_photos() == {}


def test_banner_only_on_the_right_pages(app, client, demo, monkeypatch):
    assert "page-banner" not in client.get("/vendors").get_data(as_text=True)      # nothing downloaded yet
    monkeypatch.setattr(demo_photos, "download", lambda *_: JPG)
    with app.app_context():
        demo_photos.add_demo_photos()
        used = {name for _start, name in demo_photos.PAGE_BANNERS if name}
        assert used == set(demo_photos.BANNER_PHOTOS)
        assert demo_photos.page_banner("couple.dashboard") == "site-banner-mehndi.jpg"
        for plain in ("main.home", "couple.checkout", "couple.payment_invoice", "couple.guest_qr_codes", "admin.users", None):
            assert demo_photos.page_banner(plain) is None
    assert "page-banner" in client.get("/vendors").get_data(as_text=True)
    for url in ("/login", "/register", "/register/couple", "/register/vendor"):   # these have our own pictures instead
        page = client.get(url).get_data(as_text=True)
        assert page.count("auth-photo auth-photo-") == 6 and "page-banner" not in page, url


def test_new_demo_photos_are_added_to_a_vendor_who_only_has_demo_photos(app, client, demo, monkeypatch):
    monkeypatch.setattr(demo_photos, "download", lambda *_: JPG)
    with app.app_context():
        monkeypatch.setitem(demo_photos.VENDOR_PHOTOS, "shapla@ayojon.test", [33852468])
        demo_photos.add_demo_photos()
        monkeypatch.setitem(demo_photos.VENDOR_PHOTOS, "shapla@ayojon.test", [33852468, 35985217, 33911554])
        assert demo_photos.add_demo_photos()[1] == ["Shapla Convention Hall"]
        shapla = vendor("shapla@ayojon.test")
        assert len(shapla.photos) == 3 and shapla.photos[0].filename.endswith("-33852468.jpg")
        page = client.get(f"/vendors/{shapla.id}").get_data(as_text=True)
    assert "vendor-cover-3" in page


def test_our_own_pictures_for_every_part_of_the_wedding(app, client, demo):
    home = client.get("/").get_data(as_text=True)
    assert home.count("stage-tile") == 6
    for picture in ("logo.png", "logo-mark.png", "icon.png", "alpona.svg"):
        assert f"img/{picture}" in home and client.get(f"/static/img/{picture}").status_code == 200
    for picture in demo_photos.CATEGORY_PICTURES.values():
        assert home.count(f"img/{picture}.jpg") == 2          # its part of the wedding, and its category box
    for picture, title, *_rest in demo_photos.WEDDING_STAGES:
        assert title in home and client.get(f"/static/img/{picture}.jpg").status_code == 200
    names = {"Engagement": "engagement", "Mehendi Night": "mehendi", "Gaye Holud": "holud", "Main Ceremony": "stage",
             "Reception (Bou Bhaat)": "reception", "Wedding reception": "reception"}
    for name, picture in names.items():
        assert demo_photos.stage_photo(name) == f"img/{picture}.jpg"
    assert demo_photos.stage_photo("Family dinner") is None and demo_photos.stage_photo("Catering tasting") is None
