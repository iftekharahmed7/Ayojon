"""REST API: Vendor Search & Discovery with Maps, and the Custom Package Builder."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import AddOn, CustomPackage, Package, ServiceCategory, ShortlistItem, User, VendorProfile
from app.seed import DEMO_PASSWORD, seed_demo
from app.utils import today_bd

WEDDING = today_bd() + timedelta(days=120)   # the demo couple's wedding day


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()


def login(client, email):
    response = client.post("/api/login", json={"email": email, "password": DEMO_PASSWORD})
    assert response.status_code == 200, response.get_json()
    return {"Authorization": "Bearer " + response.get_json()["token"]}


def vendor_id(app, email):
    with app.app_context():
        return User.query.filter_by(email=email).one().vendor_profile.id


def package_id(app, name):
    with app.app_context():
        return Package.query.filter_by(name=name).one().id


def addon_id(app, name):
    with app.app_context():
        return AddOn.query.filter_by(name=name).one().id


def category_id(app, name):
    with app.app_context():
        return ServiceCategory.query.filter_by(name=name).one().id


# ---------------------------------------------------------------------------
# Vendor Search & Discovery with Maps
# ---------------------------------------------------------------------------
def names(response):
    return {row["business_name"] for row in response.get_json()["results"]}


def test_filters_lists_categories_cities_and_prices(client, demo):
    body = client.get("/api/vendors/filters").get_json()
    assert "Photography" in {row["name"] for row in body["categories"]}
    assert "Dhaka" in body["cities"]
    assert body["price_range"]["min"] == 780 and body["price_range"]["max"] == 445000


def test_search_by_category_city_price_and_date(app, client, demo):
    photo = category_id(app, "Photography")
    venue = category_id(app, "Venue")
    assert names(client.get(f"/api/vendors/search?category_id={photo}")) == {
        "Alokchitro Photography", "Lens & Lace Photography"}
    assert "Phoolbari Decor" not in names(client.get("/api/vendors/search?city=Dhaka"))
    assert names(client.get(f"/api/vendors/search?category_id={venue}&min_price=300000&max_price=500000")) == {
        "Gulshan Lake View", "Banani Lake View"}
    # Banani Lake View and the rooftop are booked on the wedding day.
    on_date = client.get(f"/api/vendors/search?category_id={venue}&date={WEDDING}").get_json()["results"]
    free = {row["business_name"]: row["available_on_date"] for row in on_date}
    assert free["Banani Lake View"] is False and free["Gulshan Lake View"] is True
    only_free = names(client.get(f"/api/vendors/search?category_id={venue}&date={WEDDING}&available_only=true"))
    assert only_free == {"Gulshan Lake View", "Shapla Convention Hall"}
    # Pending vendors never show.
    assert "Rongin Mehendi" not in names(client.get("/api/vendors/search?per_page=50"))


def test_search_pagination_and_bad_filters(client, demo):
    page1 = client.get("/api/vendors/search?per_page=4").get_json()
    page2 = client.get("/api/vendors/search?per_page=4&page=2").get_json()
    assert page1["total"] == 13 and page1["pages"] == 4 and len(page1["results"]) == 4
    assert not {r["id"] for r in page1["results"]} & {r["id"] for r in page2["results"]}
    for bad in ("date=tomorrow", "city=Atlantis", "min_price=cheap", "available_only=true",
                "min_price=5000&max_price=100"):
        response = client.get(f"/api/vendors/search?{bad}")
        assert response.status_code == 400, bad


def test_map_returns_pins_for_the_same_filters(app, client, demo):
    venue = category_id(app, "Venue")
    body = client.get(f"/api/vendors/map?category_id={venue}&date={WEDDING}").get_json()
    assert body["count"] == 4
    pins = {pin["business_name"]: pin for pin in body["markers"]}
    assert pins["Gulshan Lake View"]["latitude"] == pytest.approx(23.7925)
    assert pins["Banani Lake View"]["available_on_date"] is False


def test_vendor_detail_and_availability(app, client, demo):
    lens = vendor_id(app, "lenslace@ayojon.test")
    body = client.get(f"/api/vendors/{lens}?date={WEDDING}").get_json()
    assert body["business_name"] == "Lens & Lace Photography"
    assert [p["name"] for p in body["packages"]] == ["Silver", "Gold", "Platinum"]
    assert {a["name"] for a in body["addons"]} == {"Drone shots", "Extra printed album", "Same-day edit video"}
    assert body["booked_dates"] == [(today_bd() + timedelta(days=125)).isoformat()]
    booked = (today_bd() + timedelta(days=125)).isoformat()
    assert client.get(f"/api/vendors/{lens}/availability?date={booked}").get_json()["available"] is False
    assert client.get(f"/api/vendors/{lens}/availability?date={WEDDING}").get_json()["available"] is True
    assert client.get(f"/api/vendors/{lens}/availability").status_code == 400
    pending = vendor_id(app, "rongin@ayojon.test")
    assert client.get(f"/api/vendors/{pending}").status_code == 404


def test_shortlist_add_list_remove(app, client, demo):
    couple = login(client, "couple@ayojon.test")
    lens = vendor_id(app, "lenslace@ayojon.test")
    assert client.post("/api/shortlist", json={"vendor_id": lens}).status_code == 401
    response = client.post("/api/shortlist", json={"vendor_id": lens}, headers=couple)
    assert response.status_code == 201
    assert client.post("/api/shortlist", json={"vendor_id": lens}, headers=couple).status_code == 409
    assert client.post("/api/shortlist", json={"vendor_id": "x"}, headers=couple).status_code == 400
    assert client.post("/api/shortlist", json={"vendor_id": 9999}, headers=couple).status_code == 404
    body = client.get("/api/shortlist", headers=couple).get_json()
    assert body["count"] == 1 and body["vendors"][0]["business_name"] == "Lens & Lace Photography"
    # Vendors cannot use the shortlist; other couples do not see it.
    assert client.get("/api/shortlist", headers=login(client, "shapla@ayojon.test")).status_code == 403
    assert client.get("/api/shortlist", headers=login(client, "newcouple@ayojon.test")).get_json()["count"] == 0
    assert client.delete(f"/api/shortlist/{lens}", headers=couple).status_code == 200
    assert client.delete(f"/api/shortlist/{lens}", headers=couple).status_code == 404
    with app.app_context():
        assert ShortlistItem.query.count() == 0


# ---------------------------------------------------------------------------
# Custom Package Builder
# ---------------------------------------------------------------------------
def selection(app, **extra):
    body = {
        "name": "Our dream wedding",
        "package_ids": [package_id(app, "Lakeside Wedding Night"), package_id(app, "Royal Kacchi"),
                        package_id(app, "Gold"), package_id(app, "Bridal Makeup Deluxe"),
                        package_id(app, "Grand Stage"), package_id(app, "Bridal Mehendi")],
        "addon_ids": [addon_id(app, "Extra hour of hall booking")],
        "category_budgets": [{"category_id": category_id(app, "Venue"), "amount": 450000},
                             {"category_id": category_id(app, "Catering"), "amount": 400000}],
    }
    body.update(extra)
    return body


def test_builder_options_group_real_packages_by_category(app, client, demo):
    couple = login(client, "couple@ayojon.test")
    body = client.get("/api/builder/options", headers=couple).get_json()
    assert body["wedding_budget"] == 1200000 and body["guest_count"] == 350
    groups = {group["category"]: group for group in body["categories"]}
    venues = {p["name"] for p in groups["Venue"]["packages"]}
    assert {"Lakeside Wedding Night", "Full Evening", "Rooftop Evening"} <= venues
    kacchi = next(p for p in groups["Catering"]["packages"] if p["name"] == "Royal Kacchi")
    assert kacchi["price_per_guest"] and kacchi["cost_for_you"] == 1200 * 350
    assert "Generator backup" in {a["name"] for a in groups["Venue"]["addons"]}
    only_venue = client.get(f"/api/builder/options?category_id={category_id(app, 'Venue')}", headers=couple)
    assert [g["category"] for g in only_venue.get_json()["categories"]] == ["Venue"]
    # A couple needs a wedding project first; vendors are not allowed.
    assert client.get("/api/builder/options", headers=login(client, "newcouple@ayojon.test")).status_code == 404
    assert client.get("/api/builder/options", headers=login(client, "shapla@ayojon.test")).status_code == 403


def test_preview_works_out_the_total_and_warns_over_budget(app, client, demo):
    couple = login(client, "couple@ayojon.test")
    body = client.post("/api/custom-packages/preview", json=selection(app), headers=couple).get_json()
    # 445000 + 25000 add-on + 1200 x 350 + 75000 + 60000 + 210000 + 10000
    expected = 445000 + 25000 + 420000 + 75000 + 60000 + 210000 + 10000
    assert body["total"] == expected and body["wedding_budget"] == 1200000
    assert body["over_budget"] is True and body["remaining"] == 1200000 - expected
    assert body["warning"] == "You are ৳45,000 over your budget."
    lines = {line["category"]: line for line in body["lines"]}
    assert lines["Venue"]["category_total"] == 470000 and lines["Venue"]["over_category_budget"] is True
    assert lines["Catering"]["category_total"] == 420000 and lines["Catering"]["over_category_budget"] is True
    assert lines["Photography"]["category_budget"] is None
    with app.app_context():
        assert CustomPackage.query.count() == 0           # preview saves nothing
    cheaper = selection(app, package_ids=[package_id(app, "Gold")], addon_ids=[], category_budgets=[])
    body = client.post("/api/custom-packages/preview", json=cheaper, headers=couple).get_json()
    assert body["total"] == 75000 and body["over_budget"] is False and body["warning"] is None


@pytest.mark.parametrize("change, field", [
    ({"package_ids": []}, "package_ids"),
    ({"package_ids": "1,2"}, "package_ids"),
    ({"package_ids": [99999]}, "package_ids"),
    ({"addon_ids": [99999]}, "addon_ids"),
    ({"category_budgets": [{"category_id": 1, "amount": -5}]}, "category_budgets"),
    ({"category_budgets": {"Venue": 1}}, "category_budgets"),
])
def test_builder_rejects_bad_selections(app, client, demo, change, field):
    couple = login(client, "couple@ayojon.test")
    response = client.post("/api/custom-packages", json=selection(app, **change), headers=couple)
    assert response.status_code == 400 and field in response.get_json()["errors"]


def test_builder_rules_one_package_per_category_and_matching_addons(app, client, demo):
    couple = login(client, "couple@ayojon.test")
    two_venues = selection(app, package_ids=[package_id(app, "Lakeside Wedding Night"), package_id(app, "Full Evening")])
    assert "one package per category" in client.post(
        "/api/custom-packages", json=two_venues, headers=couple).get_json()["errors"]["package_ids"]
    wrong_addon = selection(app, addon_ids=[addon_id(app, "Rain cover")])   # rooftop add-on, rooftop not chosen
    assert "choose one of its packages first" in client.post(
        "/api/custom-packages", json=wrong_addon, headers=couple).get_json()["errors"]["addon_ids"]
    with app.app_context():
        pending = Package(vendor=User.query.filter_by(email="rongin@ayojon.test").one().vendor_profile,
                          name="Hidden", price=1000)
        db.session.add(pending)
        db.session.commit()
        hidden_id = pending.id
    assert client.post("/api/custom-packages", json=selection(app, package_ids=[hidden_id]),
                       headers=couple).status_code == 400


def test_save_list_get_edit_delete(app, client, demo):
    couple = login(client, "couple@ayojon.test")
    response = client.post("/api/custom-packages", json=selection(app), headers=couple)
    assert response.status_code == 201
    saved = response.get_json()["custom_package"]
    assert saved["name"] == "Our dream wedding" and saved["over_budget"] is True
    custom_id = saved["id"]

    listing = client.get("/api/custom-packages", headers=couple).get_json()
    assert [row["id"] for row in listing["custom_packages"]] == [custom_id]

    detail = client.get(f"/api/custom-packages/{custom_id}", headers=couple).get_json()
    assert len(detail["lines"]) == 6 and detail["total"] == saved["total"]

    edit = selection(app, name="Budget version",
                     package_ids=[package_id(app, "Full Evening"), package_id(app, "Kacchi Menu"),
                                  package_id(app, "Silver")], addon_ids=[])
    updated = client.put(f"/api/custom-packages/{custom_id}", json=edit, headers=couple).get_json()["custom_package"]
    assert updated["name"] == "Budget version"
    assert updated["total"] == 350000 + 950 * 350 + 40000 and updated["over_budget"] is False

    other = login(client, "newcouple@ayojon.test")
    client.post("/api/project", headers=other, json={
        "title": "Other", "wedding_date": WEDDING.isoformat(), "city": "Dhaka",
        "expected_guest_count": 100, "total_budget": 500000, "tradition": "muslim"})
    for method in ("get", "delete"):
        assert getattr(client, method)(f"/api/custom-packages/{custom_id}", headers=other).status_code == 404
    assert client.put(f"/api/custom-packages/{custom_id}", json=edit, headers=other).status_code == 404

    assert client.delete(f"/api/custom-packages/{custom_id}", headers=couple).status_code == 200
    assert client.get(f"/api/custom-packages/{custom_id}", headers=couple).status_code == 404
    with app.app_context():
        assert CustomPackage.query.count() == 0


def test_deleting_a_vendor_package_does_not_break_saved_custom_packages(app, client, demo):
    couple = login(client, "couple@ayojon.test")
    custom_id = client.post("/api/custom-packages", json=selection(app), headers=couple).get_json()["custom_package"]["id"]
    shapla_vendor = login(client, "gulshanlake@ayojon.test")
    lakeside = package_id(app, "Lakeside Wedding Night")
    assert client.delete(f"/api/vendor/packages/{lakeside}", headers=shapla_vendor).status_code == 200
    detail = client.get(f"/api/custom-packages/{custom_id}", headers=couple)
    assert detail.status_code == 200
    assert "Venue" not in {line["category"] for line in detail.get_json()["lines"]}
    with app.app_context():
        assert VendorProfile.query.count() >= 13
