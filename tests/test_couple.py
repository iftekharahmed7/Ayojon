"""Module 1 features 2, 3 and 4: wedding project + checklist, guest list, timeline."""
from datetime import time, timedelta

from app.extensions import db
from app.models import Ceremony, ChecklistTask, ChecklistTemplate, Guest, WeddingProject
from app.utils import today_bd

from .conftest import logout, make_couple, project_data, register

HTMX = {"HX-Request": "true"}


def _project(app):
    with app.app_context():
        return WeddingProject.query.one()


# ---------------------------------------------------------------------------
# Feature 2: Wedding Project Setup & Auto Checklist
# ---------------------------------------------------------------------------
def test_new_couple_must_set_up_a_project_first(client):
    register(client, "couple", "c@example.com")
    for url in ("/couple/", "/couple/checklist", "/couple/guests", "/couple/timeline"):
        assert client.get(url).headers["Location"].endswith("/couple/project/new"), url


def test_project_setup_builds_checklist_backwards_from_the_wedding_date(app, client):
    wedding = today_bd() + timedelta(days=200)
    response = make_couple(client)
    assert response.headers["Location"].endswith("/couple/")

    with app.app_context():
        project = WeddingProject.query.one()
        assert (project.city, project.expected_guest_count, project.tradition) == ("Dhaka", 300, "muslim")
        assert project.total_budget == 800000 and project.wedding_date == wedding

        expected = ChecklistTemplate.query.filter(
            (ChecklistTemplate.tradition.is_(None)) | (ChecklistTemplate.tradition == "muslim")).all()
        tasks = ChecklistTask.query.all()
        assert len(tasks) == len(expected) > 10
        for task in tasks:
            assert task.is_auto and not task.is_done
            assert task.due_date == wedding - timedelta(days=task.days_before)   # counted back
            assert task.due_date <= wedding
        titles = {t.title for t in tasks}
        assert "Book the kazi for the nikah" in titles                 # fits the tradition
        assert "Book the purohit for the ceremony" not in titles       # other traditions left out

    page = client.get("/couple/").get_data(as_text=True)
    assert "Test wedding" in page and "200" in page and "৳8,00,000" in page


def test_wedding_soon_never_creates_deadlines_in_the_past(app, client):
    make_couple(client, wedding_date=(today_bd() + timedelta(days=10)).isoformat())
    with app.app_context():
        dates = [t.due_date for t in ChecklistTask.query.all()]
        assert dates and min(dates) == today_bd() and max(dates) <= today_bd() + timedelta(days=10)


def test_project_form_validation(app, client):
    register(client, "couple", "c@example.com")
    bad_values = [
        {"wedding_date": (today_bd() - timedelta(days=1)).isoformat()}, {"wedding_date": "soon"},
        {"city": "Atlantis"}, {"expected_guest_count": "0"}, {"expected_guest_count": "many"},
        {"total_budget": "-100"}, {"total_budget": "abc"}, {"tradition": "martian"},
    ]
    for bad in bad_values:
        response = client.post("/couple/project/new", data=project_data(**bad))
        assert response.status_code == 200, bad
    with app.app_context():
        assert WeddingProject.query.count() == 0 and ChecklistTask.query.count() == 0


def test_only_one_project_per_couple(app, client):
    make_couple(client)
    assert client.get("/couple/project/new").headers["Location"].endswith("/couple/project/edit")
    client.post("/couple/project/new", data=project_data(title="Second"))
    with app.app_context():
        assert WeddingProject.query.count() == 1


def test_checklist_add_complete_edit_delete_and_progress(app, client):
    make_couple(client)
    with app.app_context():
        auto_count = ChecklistTask.query.count()

    client.post("/couple/checklist/add", data={"title": "Book the band", "due_date": "2027-01-15"})
    client.post("/couple/checklist/add", data={"title": "Buy gifts", "due_date": ""})
    client.post("/couple/checklist/add", data={"title": "", "due_date": ""})          # refused
    with app.app_context():
        assert ChecklistTask.query.count() == auto_count + 2
        band = ChecklistTask.query.filter_by(title="Book the band").one()
        assert not band.is_auto and band.due_date.isoformat() == "2027-01-15"
        band_id = band.id
        assert ChecklistTask.query.filter_by(title="Buy gifts").one().due_date is None

    total = auto_count + 2
    page = client.get("/couple/checklist").get_data(as_text=True)
    assert f"0 of {total} tasks done (0%)" in page

    client.post(f"/couple/checklist/{band_id}/toggle")
    with app.app_context():
        band = db.session.get(ChecklistTask, band_id)
        assert band.is_done and band.completed_at is not None
    page = client.get("/couple/checklist").get_data(as_text=True)
    assert f"1 of {total} tasks done ({round(100 / total)}%)" in page and "Completed" in page

    client.post(f"/couple/checklist/{band_id}/toggle")                                # undo
    with app.app_context():
        assert not db.session.get(ChecklistTask, band_id).is_done

    client.post(f"/couple/checklist/{band_id}/edit", data={"title": "Book the live band", "due_date": "2027-02-01"})
    with app.app_context():
        band = db.session.get(ChecklistTask, band_id)
        assert band.title == "Book the live band" and band.due_date.isoformat() == "2027-02-01"

    client.post(f"/couple/checklist/{band_id}/delete")
    with app.app_context():
        assert db.session.get(ChecklistTask, band_id) is None


def test_checklist_htmx_returns_only_the_fragment(app, client):
    make_couple(client)
    with app.app_context():
        task_id = ChecklistTask.query.first().id
    response = client.post(f"/couple/checklist/{task_id}/toggle", headers=HTMX)
    body = response.get_data(as_text=True)
    assert response.status_code == 200 and "<html" not in body and "tasks done" in body
    response = client.post("/couple/checklist/add", data={"title": "From HTMX"}, headers=HTMX)
    assert "From HTMX" in response.get_data(as_text=True)
    response = client.post("/couple/checklist/add", data={"title": " "}, headers=HTMX)
    assert "Enter what needs to be done" in response.get_data(as_text=True)


def test_changing_the_wedding_date_moves_open_deadlines_and_functions(app, client):
    make_couple(client)
    old_date = today_bd() + timedelta(days=200)
    new_date = old_date + timedelta(days=30)
    client.post("/couple/timeline/add-standard")
    with app.app_context():
        tasks = ChecklistTask.query.order_by(ChecklistTask.days_before).all()
        done_id, locked_id, open_id = tasks[0].id, tasks[1].id, tasks[2].id
        done_due, open_days = tasks[0].due_date, tasks[2].days_before
    client.post(f"/couple/checklist/{done_id}/toggle")
    client.post(f"/couple/checklist/{locked_id}/edit", data={"title": "My own deadline", "due_date": "2027-03-03"})
    client.post("/couple/checklist/add", data={"title": "Custom", "due_date": "2027-04-04"})

    client.post("/couple/project/edit", data=project_data(wedding_date=new_date.isoformat()))
    with app.app_context():
        assert WeddingProject.query.one().wedding_date == new_date
        assert db.session.get(ChecklistTask, open_id).due_date == new_date - timedelta(days=open_days)
        assert db.session.get(ChecklistTask, done_id).due_date == done_due                      # finished: untouched
        assert db.session.get(ChecklistTask, locked_id).due_date.isoformat() == "2027-03-03"    # couple's own date
        assert ChecklistTask.query.filter_by(title="Custom").one().due_date.isoformat() == "2027-04-04"
        main = Ceremony.query.filter_by(name="Main Ceremony").one()
        assert main.date == new_date                                                             # timeline moved too


# ---------------------------------------------------------------------------
# Feature 3: Guest List Management
# ---------------------------------------------------------------------------
def _add_guest(client, name, group="family", phone="", **kwargs):
    return client.post("/couple/guests/add", data={"name": name, "phone": phone, "guest_group": group}, **kwargs)


def test_guest_add_edit_delete_keeps_the_live_headcount(app, client):
    make_couple(client)
    _add_guest(client, "Abdul Karim", "bride_side", "+880 1711-000001")
    _add_guest(client, "Salma Khatun", "groom_side")
    _add_guest(client, "Dr. Anwar", "vip", "01711000009")
    with app.app_context():
        project = WeddingProject.query.one()
        assert project.guest_count == 3            # live headcount written to the project
        assert project.expected_guest_count == 300  # the couple's estimate is left alone
        karim = Guest.query.filter_by(name="Abdul Karim").one()
        assert karim.phone == "01711000001" and karim.group == "bride_side"
        karim_id = karim.id
        assert Guest.query.filter_by(name="Salma Khatun").one().phone is None

    client.post(f"/couple/guests/{karim_id}/edit", data={"name": "Abdul Karim Mia", "phone": "", "guest_group": "family"})
    with app.app_context():
        karim = db.session.get(Guest, karim_id)
        assert (karim.name, karim.phone, karim.group) == ("Abdul Karim Mia", None, "family")
        assert WeddingProject.query.one().guest_count == 3

    client.post(f"/couple/guests/{karim_id}/delete")
    with app.app_context():
        assert Guest.query.count() == 2 and WeddingProject.query.one().guest_count == 2
    assert "2" in client.get("/couple/").get_data(as_text=True)


def test_guest_validation(app, client):
    make_couple(client)
    _add_guest(client, "", "family")
    _add_guest(client, "No Group", "")
    _add_guest(client, "Bad Group", "enemies")
    _add_guest(client, "Bad Phone", "family", "12")
    with app.app_context():
        assert Guest.query.count() == 0 and WeddingProject.query.one().guest_count == 0
    response = _add_guest(client, "Bad Phone", "family", "12", headers=HTMX)
    body = response.get_data(as_text=True)
    assert "valid phone number" in body and 'value="Bad Phone"' in body   # form keeps what was typed


def test_guest_search_and_group_filter(client):
    make_couple(client)
    _add_guest(client, "Abdul Karim", "bride_side", "01711000001")
    _add_guest(client, "Karima Begum", "groom_side", "01822000002")
    _add_guest(client, "Tareq Aziz", "friends", "01933000003")
    _add_guest(client, "100% Sure", "friends")

    def names(url):
        body = client.get(url, headers=HTMX).get_data(as_text=True)
        assert "<html" not in body                    # fragment only
        return {n for n in ("Abdul Karim", "Karima Begum", "Tareq Aziz", "100% Sure") if n in body}

    assert names("/couple/guests") == {"Abdul Karim", "Karima Begum", "Tareq Aziz", "100% Sure"}
    assert names("/couple/guests?q=KARIM") == {"Abdul Karim", "Karima Begum"}          # any letter case
    assert names("/couple/guests?q=0193") == {"Tareq Aziz"}                             # by phone
    assert names("/couple/guests?group=friends") == {"Tareq Aziz", "100% Sure"}
    assert names("/couple/guests?q=karim&group=groom_side") == {"Karima Begum"}
    assert names("/couple/guests?q=%25") == {"100% Sure"}                               # % is plain text
    assert names("/couple/guests?q=zzz") == set()
    assert names("/couple/guests?group=bogus") == {"Abdul Karim", "Karima Begum", "Tareq Aziz", "100% Sure"}

    full = client.get("/couple/guests?group=friends").get_data(as_text=True)
    assert "<html" in full and "Showing 2 of 4 guests" in full


def test_guest_htmx_add_and_delete_refresh_the_headcount(app, client):
    make_couple(client)
    body = _add_guest(client, "Abdul Karim", "bride_side", headers=HTMX).get_data(as_text=True)
    assert "<html" not in body and "Abdul Karim" in body and "guests on the list" in body
    with app.app_context():
        guest_id = Guest.query.one().id
    body = client.post(f"/couple/guests/{guest_id}/delete", headers=HTMX).get_data(as_text=True)
    assert "No guests yet" in body
    with app.app_context():
        assert WeddingProject.query.one().guest_count == 0


# ---------------------------------------------------------------------------
# Feature 4: Ceremony Templates & Timeline
# ---------------------------------------------------------------------------
def test_standard_functions_are_added_around_the_wedding_date(app, client):
    make_couple(client)
    wedding = today_bd() + timedelta(days=200)
    assert "Start with the standard functions" in client.get("/couple/timeline").get_data(as_text=True)
    client.post("/couple/timeline/add-standard")
    client.post("/couple/timeline/add-standard")            # second click adds nothing
    with app.app_context():
        rows = {c.name: c for c in Ceremony.query.all()}
        assert set(rows) == {"Gaye Holud", "Main Ceremony", "Reception (Bou Bhaat)"}
        assert rows["Gaye Holud"].date == wedding - timedelta(days=2)
        assert rows["Main Ceremony"].date == wedding and rows["Main Ceremony"].time == time(19, 0)
        assert rows["Reception (Bou Bhaat)"].date == wedding + timedelta(days=2)


def test_function_add_edit_delete_and_chronological_order(app, client):
    make_couple(client)
    day = today_bd() + timedelta(days=198)
    for name, date, at in [("Late Dinner", day, "21:00"), ("Reception", day + timedelta(days=4), "19:00"),
                           ("Morning Prayer", day, "08:30"), ("Family Lunch", day, "")]:
        client.post("/couple/timeline/new", data={"name": name, "date": date.isoformat(), "time": at,
                                                  "venue": "Shapla Hall", "notes": "Wear yellow"})
    page = client.get("/couple/timeline").get_data(as_text=True)
    page = page[page.index("tl-day"):]      # skip the "added" messages at the top of the page
    order = [page.index(n) for n in ("Morning Prayer", "Late Dinner", "Family Lunch", "Reception")]
    assert order == sorted(order)          # by date, then time; no time comes last that day
    assert "8:30 AM" in page and "Time not set" in page and "Shapla Hall" in page

    with app.app_context():
        lunch_id = Ceremony.query.filter_by(name="Family Lunch").one().id
    client.post(f"/couple/timeline/{lunch_id}/edit", data={
        "name": "Family Lunch", "date": day.isoformat(), "time": "13:00", "venue": "Home", "notes": ""})
    with app.app_context():
        lunch = db.session.get(Ceremony, lunch_id)
        assert lunch.time == time(13, 0) and lunch.venue == "Home"

    assert client.post("/couple/timeline/new", data={"name": "", "date": "nope"}).status_code == 200
    client.post(f"/couple/timeline/{lunch_id}/delete")
    with app.app_context():
        assert Ceremony.query.count() == 3


def test_single_template_can_be_added(app, client):
    make_couple(client)
    from app.models import CeremonyTemplate
    with app.app_context():
        template_id = CeremonyTemplate.query.filter_by(name="Mehendi Night").one().id
    client.post(f"/couple/timeline/add-template/{template_id}")
    assert client.post("/couple/timeline/add-template/9999").status_code == 404
    with app.app_context():
        ceremony = Ceremony.query.one()
        assert ceremony.name == "Mehendi Night" and ceremony.date == today_bd() + timedelta(days=197)


def test_family_link_is_view_only_and_can_be_switched_off(app, client):
    make_couple(client)
    client.post("/couple/timeline/add-standard")
    client.post("/couple/timeline/share")
    with app.app_context():
        token = WeddingProject.query.one().share_token
    assert token and len(token) >= 24
    logout(client)

    page = client.get(f"/schedule/{token}").get_data(as_text=True)      # no login needed
    assert "Gaye Holud" in page and "Test wedding" in page
    assert "/edit" not in page and "/delete" not in page                 # nothing to change
    assert client.get("/schedule/wrong-token").status_code == 404

    from .conftest import login
    login(client, "couple@example.com")
    client.post("/couple/timeline/unshare")
    logout(client)
    assert client.get(f"/schedule/{token}").status_code == 404


def test_couples_cannot_touch_each_others_data(app, client):
    make_couple(client)
    _add_guest(client, "Private Guest", "vip")
    client.post("/couple/timeline/add-standard")
    with app.app_context():
        guest_id = Guest.query.one().id
        task_id = ChecklistTask.query.first().id
        ceremony_id = Ceremony.query.first().id
    logout(client)

    make_couple(client, email="other@example.com")
    assert "Private Guest" not in client.get("/couple/guests").get_data(as_text=True)
    for method, url in [
        ("get", f"/couple/guests/{guest_id}/edit"), ("post", f"/couple/guests/{guest_id}/delete"),
        ("post", f"/couple/checklist/{task_id}/toggle"), ("post", f"/couple/checklist/{task_id}/delete"),
        ("get", f"/couple/checklist/{task_id}/edit"),
        ("get", f"/couple/timeline/{ceremony_id}/edit"), ("post", f"/couple/timeline/{ceremony_id}/delete"),
    ]:
        assert getattr(client, method)(url).status_code == 404, url
    with app.app_context():
        assert db.session.get(Guest, guest_id) is not None
        assert not db.session.get(ChecklistTask, task_id).is_done
        assert db.session.get(Ceremony, ceremony_id) is not None
