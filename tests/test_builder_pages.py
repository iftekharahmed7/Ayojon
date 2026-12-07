"""Module 2, feature 2: Custom Package Builder (web pages)."""
import re
from datetime import timedelta

import pytest

from app.couple.builder import MAX_CUSTOM_PACKAGES
from app.extensions import db
from app.models import AddOn, CustomPackage, Package, ServiceCategory, User, VendorProfile, WeddingProject
from app.seed import DEMO_PASSWORD, seed_demo
from app.utils import today_bd

from .conftest import login, logout, make_couple, project_data


@pytest.fixture
def couple(app, client):
    """The demo couple: 12,00,000 taka, 350 guests, Dhaka."""
    with app.app_context():
        seed_demo()
    login(client, "couple@ayojon.test", DEMO_PASSWORD)
    return client


def choose(app, *packages, addons=(), name="Dream", **budgets):
    """The form the page sends. budgets: Venue="400000"."""
    with app.app_context():
        form = {"name": name, "addon": [AddOn.query.filter_by(name=text).first().id for text in addons]}
        for text in packages:
            package = Package.query.filter_by(name=text).one()
            form[f"package_{package.vendor.category_id}"] = package.id
        for text, amount in budgets.items():
            form[f"budget_{ServiceCategory.query.filter_by(name=text).one().id}"] = amount
    return form


def total(html):
    return re.search(r'id="builder-total">(.*?)<', html).group(1)


def preview(client, form):
    response = client.post("/couple/builder/preview", data=form, headers={"HX-Request": "true"})
    assert response.status_code == 200
    return response.get_data(as_text=True)


def saved_id(app):
    with app.app_context():
        return CustomPackage.query.one().id


def test_only_couples_with_a_project(app, client):
    with app.app_context():
        seed_demo()
    assert "/login" in client.get("/couple/builder").headers["Location"]
    login(client, "shapla@ayojon.test", DEMO_PASSWORD)
    assert client.get("/couple/builder").status_code == 403
    logout(client)
    login(client, "newcouple@ayojon.test", DEMO_PASSWORD)
    assert "/couple/project/new" in client.get("/couple/builder/new").headers["Location"]


def test_the_page_offers_real_packages(app, couple):
    html = couple.get("/couple/builder/new").get_data(as_text=True)
    for text in ("Lakeside Wedding Night", "Royal Kacchi", "৳4,20,000", "Booked on your date", "Drone shots"):
        assert text in html
    assert "Rongin Mehendi" not in html                        # not approved
    assert total(html) == "৳0"
    lens = html.index("Lens &amp; Lace")
    alok = html.index("Alokchitro")
    assert alok < lens                                         # the cheaper one first...
    with app.app_context():
        vendor_id = VendorProfile.query.filter_by(business_name="Lens & Lace Photography").one().id
    couple.post(f"/couple/my-wedding/add/{vendor_id}")
    html = couple.get("/couple/builder/new").get_data(as_text=True)
    assert html.index("Lens &amp; Lace") < html.index("Alokchitro") and "In My Wedding" in html   # ...until saved


def test_live_total_and_warnings(app, couple):
    assert "Choose a package and the total will show here" in preview(couple, {})
    html = preview(couple, choose(app, "Lakeside Wedding Night", "Royal Kacchi"))
    assert total(html) == "৳8,65,000" and "৳3,35,000 of your budget is left" in html        # 1,200 x 350 guests
    everything = ("Lakeside Wedding Night", "Royal Kacchi", "Gold", "Grand Stage", "Bridal Makeup Deluxe", "Bridal Mehendi")
    html = preview(couple, choose(app, *everything, addons=["Extra hour of hall booking"], Venue="400000", Catering="5,00,000"))
    assert total(html) == "৳12,45,000" and "You are ৳45,000 over your budget" in html
    assert "Over your ৳4,00,000 budget by ৳70,000" in html and "Within your ৳5,00,000 budget" in html
    assert "Banani Lake View is booked on your wedding date" in preview(couple, choose(app, "Full Evening"))
    assert "add up to ৳13,00,000" in preview(couple, choose(app, "Full Evening", Venue="900000", Catering="400000"))
    with app.app_context():
        assert CustomPackage.query.count() == 0                # the live total saves nothing


def test_only_allowed_choices_count(app, couple):
    html = preview(couple, choose(app, "Gold", addons=["Generator backup"]))       # another vendor's optional service
    assert total(html) == "৳75,000" and "Generator" not in html
    form = choose(app, "Gold")
    with app.app_context():
        venue = ServiceCategory.query.filter_by(name="Venue").one().id
        gold = Package.query.filter_by(name="Gold").one()
        assert total(preview(couple, {f"package_{venue}": gold.id})) == "৳0"        # photography is not a venue
        gold.vendor.status = "rejected"
        db.session.commit()
    assert total(preview(couple, form)) == "৳0"                                     # no longer approved
    assert total(preview(couple, {"package_1": "abc", "package_2": "99999", "addon": ["x", "-1"]})) == "৳0"


def test_save_open_edit_delete(app, couple):
    assert "You have not built a package yet" in couple.get("/couple/builder").get_data(as_text=True)
    form = choose(app, "Lakeside Wedding Night", "Gold", addons=["Generator backup", "Drone shots"], Venue="500000")
    opened = couple.post("/couple/builder/new", data=form, follow_redirects=True).get_data(as_text=True)
    assert "&#39;Dream&#39; saved" in opened and total(opened) == "৳5,38,000"
    package_id = saved_id(app)

    edit = couple.get(f"/couple/builder/{package_id}/edit").get_data(as_text=True)
    assert edit.count(" checked") == 2 + 2 + 4 and 'value="500000"' in edit and 'value="Dream"' in edit
    form = choose(app, "Rooftop Evening", "Gold", name="Smaller", Venue="250000", Photography="80000")
    edited = couple.post(f"/couple/builder/{package_id}/edit", data=form, follow_redirects=True).get_data(as_text=True)
    assert "&#39;Smaller&#39; updated" in edited and total(edited) == "৳3,05,000"
    with app.app_context():
        row = CustomPackage.query.one()
        assert len(row.items) == 2 and row.addons == [] and len(row.budgets) == 2

    listed = couple.get("/couple/builder").get_data(as_text=True)
    assert "Smaller" in listed and "Within budget" in listed
    couple.post(f"/couple/builder/{package_id}/delete")
    assert couple.get(f"/couple/builder/{package_id}").status_code == 404
    with app.app_context():
        assert CustomPackage.query.count() == 0


def test_mistakes_are_explained(app, couple):
    assert "Choose at least one package" in couple.post("/couple/builder/new", data={"name": "x"}).get_data(as_text=True)
    form = choose(app, "Gold", Photography="lots")
    html = couple.post("/couple/builder/new", data=form).get_data(as_text=True)
    assert "Use a number in taka" in html and 'value="lots"' in html and 'value="Dream"' in html
    assert "is not a number" in preview(couple, form)
    unnamed = couple.post("/couple/builder/new", data=choose(app, "Gold", name=""), follow_redirects=True)
    assert "My custom package" in unnamed.get_data(as_text=True)


def test_there_is_a_limit(app, couple):
    with app.app_context():
        project = WeddingProject.query.join(User).filter_by(email="couple@ayojon.test").one()
        db.session.add_all(CustomPackage(project=project, name=f"P{i}") for i in range(MAX_CUSTOM_PACKAGES))
        db.session.commit()
    assert couple.post("/couple/builder/new", data=choose(app, "Gold")).headers["Location"] == "/couple/builder"
    html = couple.get("/couple/builder").get_data(as_text=True)
    assert "Build a new package</a>" not in html


def test_other_couples_cannot_see_or_change_it(app, couple):
    couple.post("/couple/builder/new", data=choose(app, "Gold"))
    package_id = saved_id(app)
    logout(couple)
    make_couple(couple, "other@example.com")
    for url in (f"/couple/builder/{package_id}", f"/couple/builder/{package_id}/edit"):
        assert couple.get(url).status_code == 404
    assert couple.post(f"/couple/builder/{package_id}/edit", data=choose(app, "Silver")).status_code == 404
    assert couple.post(f"/couple/builder/{package_id}/delete").status_code == 404
    assert saved_id(app) == package_id


def test_when_a_vendor_leaves(app, couple):
    couple.post("/couple/builder/new", data=choose(app, "Gold", "Full Evening"))
    package_id = saved_id(app)
    with app.app_context():
        VendorProfile.query.filter_by(business_name="Banani Lake View").one().user.active = False
        db.session.delete(Package.query.filter_by(name="Gold").one())
        db.session.commit()
    html = couple.get(f"/couple/builder/{package_id}").get_data(as_text=True)
    assert "No longer available" in html and "Full Evening (Banani Lake View)" in html and total(html) == "৳0"
    assert "Needs a change" in couple.get("/couple/builder").get_data(as_text=True)
    assert couple.get(f"/couple/builder/{package_id}/edit").status_code == 200


def test_use_in_my_package_button(app, couple):
    with app.app_context():
        gold = Package.query.filter_by(name="Gold").one()
        gold_id, vendor_id = gold.id, gold.vendor_id
    link = f"/couple/builder/new?package={gold_id}"
    assert link in couple.get(f"/vendors/{vendor_id}").get_data(as_text=True)
    assert total(couple.get(link).get_data(as_text=True)) == "৳75,000"
    for wrong in ("abc", "99999", ""):
        assert total(couple.get(f"/couple/builder/new?package={wrong}").get_data(as_text=True)) == "৳0"


def test_module_2_from_start_to_finish(app, client):
    """One new couple uses all four features."""
    with app.app_context():
        seed_demo()
    make_couple(client, total_budget="900000", expected_guest_count="200")
    day = project_data()["wedding_date"]
    # 2.1 search, see who is free and save a vendor
    html = client.get(f"/vendors?q=photo&date={day}&available=1").get_data(as_text=True)
    assert "2 vendors found" in html
    with app.app_context():
        lens = VendorProfile.query.filter_by(business_name="Lens & Lace Photography").one()
        lens_id, silver, gold = lens.id, lens.packages[0].id, lens.packages[1].id
        kacchi = Package.query.filter_by(name="Kacchi Menu").one()
        kacchi_id, catering = kacchi.id, kacchi.vendor.category_id
    client.post(f"/couple/my-wedding/add/{lens_id}")
    assert "Lens &amp; Lace" in client.get("/couple/my-wedding").get_data(as_text=True)
    # 2.3 compare two packages
    html = client.post("/couple/package-comparison", data={"package_ids": [silver, gold]}).get_data(as_text=True)
    assert f"/couple/builder/new?package={gold}" in html
    # 2.2 build a package with one of them
    photo = choose(app, "Gold")
    html = client.post("/couple/builder/new", data={**photo, f"package_{catering}": kacchi_id},
                       follow_redirects=True).get_data(as_text=True)
    assert total(html) == "৳2,65,000" and "৳6,35,000 of your budget is left" in html
    # 2.4 the AI planner opens
    assert client.get("/couple/chat").status_code == 200
    assert (today_bd() + timedelta(days=200)).isoformat() == day
