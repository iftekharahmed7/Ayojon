"""Module 2, feature 1: Vendor Search & Discovery with Maps (web pages)."""
import json
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from app.extensions import db
from app.models import Package, ServiceCategory, ShortlistItem, User, VendorBookedDate, VendorProfile
from app.seed import DEMO_PASSWORD, seed_demo, seed_demo_reviews
from app.utils import today_bd

from .conftest import login, logout

WEDDING = today_bd() + timedelta(days=120)      # the demo couple's wedding date


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()
        seed_demo_reviews()       # Module 3: the ratings come from reviews of completed bookings
        db.session.commit()


def page(client, url):
    response = client.get(url)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def names(html):
    """The vendors on the results page, in order."""
    return re.findall(r'<h3 class="mb-1">.*?<a [^>]*>(.*?)</a></h3>', html)


def pins(html):
    return json.loads(re.search(r'id="map-pins">(.*?)</script>', html).group(1))


def category(app, name):
    with app.app_context():
        return ServiceCategory.query.filter_by(name=name).one().id


def vendor_id(app, email):
    with app.app_context():
        return User.query.filter_by(email=email).one().vendor_profile.id


def test_every_menu_link_opens_in_a_freshly_started_site():
    """Starts Python again, because other test files can load a page the real site forgot to load."""
    code = ("from app import create_app\n"
            "pages = {rule.endpoint for rule in create_app().url_map.iter_rules()}\n"
            "missing = {'couple.builder', 'couple.chat', 'couple.my_wedding', 'couple.package_comparison', 'main.vendors'} - pages\n"
            "assert not missing, missing\n")
    result = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parent.parent,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_search_filters(app, client, demo):
    everything = page(client, "/vendors")
    assert "13 vendors found" in everything
    assert "Rongin Mehendi" not in everything                                  # still waiting for approval

    venue = category(app, "Venue")
    assert len(names(page(client, f"/vendors?category={venue}"))) == 4
    assert names(page(client, "/vendors?city=Sylhet")) == ["Mayabi Makeover"]
    assert names(page(client, "/vendors?q=drone")) == ["Lens &amp; Lace Photography"]     # found in an optional service
    assert names(page(client, "/vendors?q=BANANI+hall")) == ["Banani Lake View"]
    assert names(page(client, f"/vendors?category={venue}&min_price=200000&max_price=4,00,000")) == [
        "Banani Lake View", "Dhanmondi Rooftop Venue"]
    top = names(page(client, "/vendors?rating=4.5"))
    # Ratings come from the demo reviews (Module 3): Lens & Lace 5.0, Royal Decor 4.0, Dhanmondi 3.5
    assert "Lens &amp; Lace Photography" in top and "Royal Decor" not in top and "Dhanmondi Rooftop Venue" not in top
    assert "No vendors match" in page(client, "/vendors?city=Barishal")


def test_search_sorting_and_pages(app, client, demo):
    venue = category(app, "Venue")
    prices = names(page(client, f"/vendors?category={venue}&sort=price_low"))
    assert prices[0] == "Shapla Convention Hall" and prices[-1] == "Gulshan Lake View"
    assert names(page(client, f"/vendors?category={venue}&sort=price_high")) == prices[::-1]
    assert names(page(client, f"/vendors?category={venue}&sort=name"))[0] == "Banani Lake View"
    assert names(page(client, f"/vendors?category={venue}"))[0] == "Gulshan Lake View"      # top rated first

    first, second = page(client, "/vendors"), page(client, "/vendors?page=2")
    assert len(names(first)) == 8 and len(names(second)) == 5
    assert not set(names(first)) & set(names(second))
    assert names(second)[-1] == "Dhanmondi Rooftop Venue"                      # lowest rated, so last
    assert len(pins(first)) == 13                                              # the map shows every page
    assert names(page(client, "/vendors?page=99")) == names(second)
    links = re.findall(r'href="(/vendors\?[^"]*page=\d[^"]*)"', page(client, "/vendors?_external=1&sort=name"))
    assert len(links) == 2 and not any("_external" in link for link in links)   # only search fields go in page links


def test_search_by_date(app, client, demo):
    venue = category(app, "Venue")
    url = f"/vendors?category={venue}&date={WEDDING.isoformat()}"
    html = page(client, url)
    assert html.count("Booked on") == 2 and len(names(html)) == 4
    free = page(client, url + "&available=1")
    assert set(names(free)) == {"Gulshan Lake View", "Shapla Convention Hall"}
    assert all(pin["free"] for pin in pins(free))


def test_wrong_values_are_explained_and_left_out(client, demo):
    html = page(client, "/vendors?min_price=abc")
    assert "Use a number in taka" in html and "13 vendors found" in html
    assert "The highest price must be more" in page(client, "/vendors?min_price=5000&max_price=100")
    assert "Choose today or a later date" in page(client, f"/vendors?date={today_bd() - timedelta(days=1)}")
    assert "Choose a date to see who is free" in page(client, "/vendors?available=1&date=")
    for url in ("/vendors?category=x&city=Paris&rating=9&sort=z&page=-1", "/vendors?min_price=NaN&max_price=Infinity"):
        assert "13 vendors found" in page(client, url)


def test_couple_gets_their_own_date_and_city(client, demo):
    assert "Your wedding date" not in page(client, "/vendors")
    login(client, "couple@ayojon.test", DEMO_PASSWORD)
    html = page(client, "/vendors")
    assert "Your wedding date" in html and f'value="{WEDDING.isoformat()}"' in html
    assert 'data-focus-city="Dhaka"' in html
    assert "Your wedding date" not in page(client, "/vendors?date=")           # the couple emptied the box
    # A couple that has not set up a wedding yet can still search.
    logout(client)
    login(client, "newcouple@ayojon.test", DEMO_PASSWORD)
    assert "13 vendors found" in page(client, "/vendors")


def test_vendor_page_shows_map_rating_and_availability(app, client, demo):
    banani = vendor_id(app, "bananilake@ayojon.test")
    html = page(client, f"/vendors/{banani}?date={WEDDING.isoformat()}")
    assert "Booked on" in html and "4.5" in html and "Get directions in Google Maps" in html
    assert pins(html)[0]["name"] == "Banani Lake View"
    assert "Valet parking" in html and "Service charge: 10%" in html           # not included / extra charges
    assert "Free on" in page(client, f"/vendors/{banani}?date={WEDDING + timedelta(days=1)}")
    with app.app_context():
        db.session.get(VendorProfile, banani).latitude = None
        db.session.commit()
    assert "map-pins" not in page(client, f"/vendors/{banani}")


def test_each_vendor_card_links_to_google_maps(app, client, demo):
    banani = vendor_id(app, "bananilake@ayojon.test")
    with app.app_context():
        profile = db.session.get(VendorProfile, banani)
        lat, lng = profile.latitude, profile.longitude
    html = page(client, "/vendors")
    link = f"https://www.google.com/maps/search/?api=1&query={lat},{lng}"
    assert link in html
    assert html.count(">\n                    Google Maps</a>") == html.count('data-show-pin="')   # one per card on the map

    with app.app_context():                                         # no location: no button
        db.session.get(VendorProfile, banani).latitude = None
        db.session.commit()
    assert link not in page(client, "/vendors")


def test_vendor_name_cannot_break_the_map(app, client, demo):
    with app.app_context():
        vendor = VendorProfile.query.filter_by(business_name="Henna Haat").one()
        vendor.business_name = "</script><script>alert(1)</script>"
        db.session.commit()
    html = page(client, "/vendors?q=mehendi")
    assert "<script>alert(1)" not in html
    assert pins(html)[0]["name"] == "</script><script>alert(1)</script>"


def test_my_wedding(app, client, demo):
    lens, banani = vendor_id(app, "lenslace@ayojon.test"), vendor_id(app, "bananilake@ayojon.test")
    assert "Log in to save" in page(client, "/vendors")
    assert client.post(f"/couple/my-wedding/add/{lens}").status_code == 302     # sent to the log-in page
    login(client, "shapla@ayojon.test", DEMO_PASSWORD)
    assert client.post(f"/couple/my-wedding/add/{lens}").status_code == 403     # vendors cannot
    logout(client)

    login(client, "couple@ayojon.test", DEMO_PASSWORD)
    assert "You haven't booked or saved any vendors yet." in page(client, "/couple/my-wedding")
    back = client.post(f"/couple/my-wedding/add/{lens}", data={"next": "/vendors?q=lens"})
    assert back.headers["Location"] == "/vendors?q=lens"
    client.post(f"/couple/my-wedding/add/{lens}")                               # twice is still one
    away = client.post(f"/couple/my-wedding/add/{banani}", data={"next": "https://evil.example/"})
    assert away.headers["Location"] == "/couple/my-wedding"
    html = page(client, "/couple/my-wedding")
    assert [name.strip() for name in re.findall(r'<a class="fw-bold"[^>]*>(.*?)</a>', html, re.DOTALL)] == ["Lens &amp; Lace Photography", "Banani Lake View"]
    assert ">Free<" in html and ">Booked<" in html
    assert "Added - remove" in page(client, "/vendors?q=lens")
    with app.app_context():
        assert ShortlistItem.query.count() == 2
        db.session.get(VendorProfile, banani).status = "rejected"
        db.session.commit()
    assert "Banani Lake View" not in page(client, "/couple/my-wedding")         # no longer approved
    client.post(f"/couple/my-wedding/add/{banani}")
    client.post(f"/couple/my-wedding/remove/{lens}")
    client.post(f"/couple/my-wedding/remove/{lens}")
    assert "You haven't booked or saved any vendors yet." in page(client, "/couple/my-wedding")


def test_vendor_puts_a_pin_on_the_map(app, client, approved_vendor):
    def save(**values):
        return client.post("/vendor/profile/edit", data={
            "business_name": "Shapla Hall", "category_id": str(category(app, "Venue")), "city": "Dhaka",
            "contact_phone": "01812345678", "description": "", **values})

    assert pins(page(client, "/vendors")) == []
    for wrong in ({"latitude": "51.5", "longitude": "-0.1"}, {"latitude": "abc", "longitude": "90"},
                  {"latitude": "23.8", "longitude": ""}, {"latitude": "nan", "longitude": "nan"}):
        assert "put your pin inside Bangladesh" in save(**wrong).get_data(as_text=True)
    assert save(latitude="23.7925", longitude="90.4078").status_code == 302
    assert pins(page(client, "/vendors"))[0]["lat"] == 23.7925
    assert 'value="23.7925"' in page(client, "/vendor/profile/edit")
    save(latitude="", longitude="")
    assert pins(page(client, "/vendors")) == []


def test_vendor_marks_booked_dates(app, client, approved_vendor):
    day = (today_bd() + timedelta(days=30)).isoformat()
    client.post("/vendor/booked-dates/add", data={"date": day})
    client.post("/vendor/booked-dates/add", data={"date": day})
    client.post("/vendor/booked-dates/add", data={"date": (today_bd() - timedelta(days=1)).isoformat()})
    client.post("/vendor/booked-dates/add", data={"date": "x"})
    with app.app_context():
        assert [row.date.isoformat() for row in VendorBookedDate.query.all()] == [day]
        row_id = VendorBookedDate.query.one().id
    assert "Dates you are booked (1)" in page(client, "/vendor/dashboard")
    assert "No vendors match" in page(client, f"/vendors?date={day}&available=1")
    client.post(f"/vendor/booked-dates/{row_id}/delete")
    assert "1 vendor found" in page(client, f"/vendors?date={day}&available=1")


def test_vendor_cannot_remove_another_vendors_date(app, client, demo):
    with app.app_context():
        row_id = VendorBookedDate.query.join(VendorProfile).filter_by(business_name="Banani Lake View").one().id
    login(client, "shapla@ayojon.test", DEMO_PASSWORD)
    assert client.post(f"/vendor/booked-dates/{row_id}/delete").status_code == 404


def test_package_per_guest_exclusions_and_extra_charges(app, client, approved_vendor):
    form = {"name": "Kacchi", "price": "900", "inclusions": "Kacchi\nBorhani", "price_per_guest": "1",
            "exclusions": "Soft drinks\n\n  Cake ", "extra_charges": "Delivery: 5,000 taka"}
    assert client.post("/vendor/packages/new", data=form).status_code == 302
    with app.app_context():
        package = Package.query.one()
        assert package.price_per_guest and package.exclusion_list == ["Soft drinks", "Cake"]
        assert package.extra_charge_list == ["Delivery: 5,000 taka"]
        package_id = package.id
    edit = page(client, f"/vendor/packages/{package_id}/edit")
    assert "checked" in edit and "Soft drinks" in edit
    assert "900 per guest" in page(client, f"/vendors/{approved_vendor}")
    form.pop("price_per_guest")
    client.post(f"/vendor/packages/{package_id}/edit", data={**form, "exclusions": ""})
    with app.app_context():
        package = db.session.get(Package, package_id)
        assert not package.price_per_guest and package.exclusion_list == []


def test_demo_data_can_be_added_to_an_old_database(app, demo):
    """A laptop that was set up before Module 2 gets the details and ratings without losing a vendor's own text."""
    with app.app_context():
        lens = VendorProfile.query.filter_by(business_name="Lens & Lace Photography").one()
        lens.rating_avg, lens.rating_count = None, 0
        silver = next(package for package in lens.packages if package.name == "Silver")
        silver.exclusions, silver.extra_charges = "My own text", ""
        db.session.commit()
        seed_demo()
        seed_demo_reviews()       # Module 3: the rating is worked out again from the reviews
        db.session.commit()
        assert lens.rating_avg == 5.0 and lens.rating_count == 3
        assert silver.exclusions == "My own text" and silver.extra_charges
