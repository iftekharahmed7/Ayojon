"""Module 3, feature 4: Budget Optimiser with What-If Scenarios."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app import booking_models as b
from app.booking_models import BookingRequest
from app.budget_models import BudgetScenario
from app.extensions import db
from app.models import CategoryBudget, CustomPackage, ServiceCategory, User, VendorProfile, WeddingProject
from app.seed import DEMO_PASSWORD, seed_demo
from app.utils import today_bd

from .conftest import login, logout, make_couple

HX = {"HX-Request": "true"}


@pytest.fixture
def couple(app, client):
    with app.app_context():
        seed_demo()
    login(client, "couple@ayojon.test", DEMO_PASSWORD)
    return client


def cid(app, name):
    with app.app_context():
        return ServiceCategory.query.filter_by(name=name).one().id


def total_budget(app):
    with app.app_context():
        return WeddingProject.query.one().total_budget


def page(client, url="/couple/budget"):
    response = client.get(url)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def save(client, app, name="Smaller", total="700000", venue="300000", catering="200000", **extra):
    data = {"action": "save", "name": name, "total_budget": total, "plan": "",
            f"amount_{cid(app, 'Venue')}": venue, f"amount_{cid(app, 'Catering')}": catering, **extra}
    return client.post("/couple/budget/whatif", data=data, follow_redirects=True)


def one_scenario_id(app):
    with app.app_context():
        return BudgetScenario.query.order_by(BudgetScenario.id.desc()).first().id


def test_page_opens_and_starts_from_the_real_budget(app, couple):
    html = page(couple)
    assert "Budget optimiser" in html and "Budget by category" in html and "What-if scenario" in html
    assert "Venue" in html and "Catering" in html and "No scenarios yet" in html
    assert 'name="total_budget"' in html and 'value="1200000"' in html            # the demo couple's budget


def test_page_needs_a_couple(app, client):
    assert client.get("/couple/budget").status_code == 302


def test_live_preview_compares_with_the_real_budget(app, couple):
    venue, catering = cid(app, "Venue"), cid(app, "Catering")
    html = couple.post("/couple/budget/preview", headers=HX, data={
        "total_budget": "900000", f"amount_{venue}": "400000", f"amount_{catering}": "300000"}).get_data(as_text=True)
    assert "Total budget" in html and "Not planned yet" in html and "fits inside its total" in html
    over = couple.post("/couple/budget/preview", headers=HX, data={
        "total_budget": "500000", f"amount_{venue}": "400000", f"amount_{catering}": "300000"}).get_data(as_text=True)
    assert "more than the total" in over and "cannot be applied" in over
    bad = couple.post("/couple/budget/preview", headers=HX, data={"total_budget": "abc"}).get_data(as_text=True)
    assert "Fix the numbers" in bad


def test_saving_a_scenario_does_not_change_the_real_budget(app, couple):
    html = save(couple, app).get_data(as_text=True)
    assert "Scenario &#39;Smaller&#39; saved" in html or "saved. Your real budget has not changed" in html
    assert "Smaller" in html
    with app.app_context():
        scenario = BudgetScenario.query.one()
        assert scenario.total_budget == Decimal("700000.00") and scenario.status == "draft"
        assert sorted(item.amount for item in scenario.items) == [Decimal("200000.00"), Decimal("300000.00")]
        assert CategoryBudget.query.count() == 0
    assert total_budget(app) == Decimal("1200000.00")


def test_saving_is_checked(app, couple):
    assert "Give the scenario a name" in save(couple, app, name="").get_data(as_text=True)
    assert "marked in red" in save(couple, app, total="").get_data(as_text=True)
    assert "marked in red" in save(couple, app, venue="lots").get_data(as_text=True)
    with app.app_context():
        assert BudgetScenario.query.count() == 0


def test_scenario_limit(app, couple):
    for number in range(10):
        save(couple, app, name=f"S{number}")
    assert "up to 10 scenarios" in save(couple, app, name="One too many").get_data(as_text=True)
    with app.app_context():
        assert BudgetScenario.query.count() == 10


def test_applying_a_scenario_changes_the_real_budget(app, couple):
    save(couple, app)
    scenario_id = one_scenario_id(app)
    html = couple.post(f"/couple/budget/scenarios/{scenario_id}/apply", data={"plan": ""},
                       follow_redirects=True).get_data(as_text=True)
    assert "is now your budget" in html and "Applied" in html
    assert total_budget(app) == Decimal("700000.00")
    with app.app_context():
        plan = CustomPackage.query.one()
        assert plan.name == "Budget plan"
        assert {row.category_id: row.amount for row in plan.budgets} == {
            cid(app, "Venue"): Decimal("300000.00"), cid(app, "Catering"): Decimal("200000.00")}
        assert BudgetScenario.query.one().status == "applied"
    # the page now shows the new numbers as the "real" budget
    assert 'value="700000"' in page(couple)
    # a second scenario replaces the category budgets of the same plan (no duplicate rows)
    save(couple, app, name="Again", total="600000", venue="250000", catering="100000")
    couple.post(f"/couple/budget/scenarios/{one_scenario_id(app)}/apply", data={"plan": ""})
    with app.app_context():
        assert CustomPackage.query.count() == 1
        assert sorted(row.amount for row in CategoryBudget.query) == [Decimal("100000.00"), Decimal("250000.00")]


def test_a_scenario_that_is_over_its_total_cannot_be_applied(app, couple):
    save(couple, app, total="500000", venue="400000", catering="300000")
    html = couple.post(f"/couple/budget/scenarios/{one_scenario_id(app)}/apply", data={"plan": ""},
                       follow_redirects=True).get_data(as_text=True)
    assert "more than the" in html
    assert total_budget(app) == Decimal("1200000.00")
    with app.app_context():
        assert BudgetScenario.query.one().status == "draft" and CustomPackage.query.count() == 0


def test_discarding_and_reopening_a_scenario(app, couple):
    save(couple, app)
    scenario_id = one_scenario_id(app)
    html = page(couple, f"/couple/budget?scenario={scenario_id}")
    assert "What-if scenario: Smaller" in html and 'value="700000"' in html and 'value="300000"' in html
    html = couple.post(f"/couple/budget/scenarios/{scenario_id}/delete", follow_redirects=True).get_data(as_text=True)
    assert "discarded" in html
    with app.app_context():
        assert BudgetScenario.query.count() == 0
    assert couple.get(f"/couple/budget?scenario={scenario_id}").status_code == 404


def test_reduce_and_move_buttons(app, couple):
    venue, catering = cid(app, "Venue"), cid(app, "Catering")
    base = {"total_budget": "800000", f"amount_{venue}": "300000", f"amount_{catering}": "400000", "plan": ""}
    html = couple.post("/couple/budget/whatif", data={**base, "action": "reduce", "reduce_percent": "10",
                                                      "reduce_scale": "1"}).get_data(as_text=True)
    assert 'value="720000"' in html and 'value="270000"' in html and 'value="360000"' in html
    only_total = couple.post("/couple/budget/whatif", data={**base, "action": "reduce",
                                                            "reduce_percent": "10"}).get_data(as_text=True)
    assert 'value="720000"' in only_total and 'value="300000"' in only_total
    assert "percent from 1 to 90" in couple.post("/couple/budget/whatif", data={**base, "action": "reduce",
                                                                                "reduce_percent": "95"}).get_data(as_text=True)
    moved = couple.post("/couple/budget/whatif", data={**base, "action": "move", "move_from": str(catering),
                                                       "move_to": str(venue), "move_amount": "100000"}).get_data(as_text=True)
    assert 'value="400000"' in moved and 'value="300000"' in moved and 'value="800000"' in moved
    too_much = couple.post("/couple/budget/whatif", data={**base, "action": "move", "move_from": str(venue),
                                                          "move_to": str(catering), "move_amount": "999999"}).get_data(as_text=True)
    assert "only has" in too_much
    assert "different categories" in couple.post("/couple/budget/whatif", data={
        **base, "action": "move", "move_from": str(venue), "move_to": str(venue), "move_amount": "5"}).get_data(as_text=True)
    assert couple.post("/couple/budget/whatif", data={**base, "action": "reset"}).status_code == 302
    assert total_budget(app) == Decimal("1200000.00")                            # none of this touched the real budget


def test_booked_money_shows_as_actual_spending(app, couple):
    with app.app_context():
        project = WeddingProject.query.one()
        vendor = (VendorProfile.query.join(User, VendorProfile.user_id == User.id)
                  .filter(User.email == "shapla@ayojon.test").one())
        day = today_bd() + timedelta(days=60)
        db.session.add_all([
            BookingRequest(project_id=project.id, vendor_id=vendor.id, service_date=day, guest_count=300,
                           estimated_cost=Decimal("180000"), status=b.ACCEPTED),
            BookingRequest(project_id=project.id, vendor_id=vendor.id, service_date=day + timedelta(days=1), guest_count=300,
                           estimated_cost=Decimal("999999"), status=b.PENDING),         # not accepted: must not count
        ])
        db.session.commit()
    html = page(couple)
    assert "1,80,000" in html and "9,99,999" not in html
    assert "No budget set" in html                                                # booked in Venue, no budget set for it yet
    # a what-if that sets Venue below what is already booked gets a warning
    venue = cid(app, "Venue")
    preview = couple.post("/couple/budget/preview", headers=HX, data={
        "total_budget": "900000", f"amount_{venue}": "100000"}).get_data(as_text=True)
    assert "Venue is set below" in preview


def test_one_couple_cannot_open_anothers_scenario(app, couple):
    save(couple, app)
    scenario_id = one_scenario_id(app)
    logout(couple)
    make_couple(couple, email="second@example.com")
    assert couple.get(f"/couple/budget?scenario={scenario_id}").status_code == 404
    assert couple.post(f"/couple/budget/scenarios/{scenario_id}/apply").status_code == 404
    assert couple.post(f"/couple/budget/scenarios/{scenario_id}/delete").status_code == 404
    assert "No scenarios yet" in page(couple)
