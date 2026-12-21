"""Module 2, feature 3: Package Comparison."""
import pytest

from app.models import Package, ServiceCategory
from app.extensions import db
from app.seed import DEMO_PASSWORD, seed_demo, seed_demo_reviews

from .conftest import login


@pytest.fixture
def couple(app, client):
    with app.app_context():
        seed_demo()
        seed_demo_reviews()       # Module 3: vendor ratings come from reviews
        db.session.commit()
    login(client, "couple@ayojon.test", DEMO_PASSWORD)
    return client


def ids(app, *names):
    with app.app_context():
        return [Package.query.filter_by(name=name).one().id for name in names]


def compare(client, package_ids):
    return client.post("/couple/package-comparison", data={"package_ids": package_ids},
                       follow_redirects=True).get_data(as_text=True)


def test_choosing_packages(app, couple):
    assert "Choose a service category above" in couple.get("/couple/package-comparison").get_data(as_text=True)
    with app.app_context():
        photo = ServiceCategory.query.filter_by(name="Photography").one().id
    html = couple.get(f"/couple/package-comparison?category_id={photo}&max_price=80000").get_data(as_text=True)
    assert "Silver" in html and "Gold" in html and "Platinum" not in html


def test_comparing_three_packages(app, couple):
    html = compare(couple, ids(app, "Silver", "Gold", "Three Event Package"))
    assert "Package Comparison Results" in html
    assert "5.0" in html and "4.7" in html                                # ratings (from the demo reviews)
    assert "Not Included" in html and "Possible Extra Charges" in html
    assert "Extra hour: 5,000 taka" in html and "Drone shots" in html
    assert "Free on" in html                                              # on the couple's wedding date
    assert "Total For Your Guests" not in html


def test_catering_shows_the_total_for_the_guest_count(app, couple):
    html = compare(couple, ids(app, "Kacchi Menu", "Royal Kacchi"))
    assert "Total For Your Guests" in html and "350 guests" in html
    assert "৳3,32,500" in html and "৳4,20,000" in html


def test_wrong_choices(app, couple):
    silver, gold, platinum, single = ids(app, "Silver", "Gold", "Platinum", "Single Event")
    venue, = ids(app, "Full Evening")
    assert "between 2 and 3" in compare(couple, [silver])
    assert "between 2 and 3" in compare(couple, [silver, gold, platinum, single])
    assert "same package twice" in compare(couple, [silver, silver])
    assert "same service category" in compare(couple, [silver, venue])
    assert "unavailable" in compare(couple, [silver, 99999])
