"""REST API: Feature 04, ceremony templates and the timeline."""
from datetime import timedelta

from app.extensions import db
from app.models import Ceremony, CeremonyTemplate
from app.utils import today_bd

from .conftest import logout, make_couple
from .test_api import couple_headers, token_for

DAY = (today_bd() + timedelta(days=198)).isoformat()
BODY = {"name": "Mehendi Night", "date": DAY, "time": "18:00", "venue": "Shapla Hall", "notes": "Wear yellow"}


def test_ceremony_endpoints_need_a_couple_with_a_project(app, client, approved_vendor):
    logout(client)
    assert client.get("/api/ceremonies").status_code == 401
    vendor = token_for(client, "vendor@example.com")
    assert client.get("/api/ceremonies", headers=vendor).status_code == 403
    no_project = couple_headers(client, with_project=False)
    assert client.get("/api/ceremonies", headers=no_project).status_code == 404


def test_create_list_get_update_delete(app, client):
    headers = couple_headers(client)
    assert client.get("/api/ceremonies", headers=headers).get_json()["count"] == 0

    created = client.post("/api/ceremonies", json=BODY, headers=headers)
    assert created.status_code == 201
    ceremony = created.get_json()["ceremony"]
    assert ceremony["name"] == "Mehendi Night" and ceremony["time"] == "18:00"

    client.post("/api/ceremonies", json={"name": "Morning Prayer", "date": DAY, "time": "08:30"}, headers=headers)
    client.post("/api/ceremonies", json={"name": "Family Lunch", "date": DAY}, headers=headers)   # no time
    names = [c["name"] for c in client.get("/api/ceremonies", headers=headers).get_json()["ceremonies"]]
    assert names == ["Morning Prayer", "Mehendi Night", "Family Lunch"]    # by time; no time comes last

    url = f"/api/ceremonies/{ceremony['id']}"
    assert client.get(url, headers=headers).get_json()["ceremony"]["venue"] == "Shapla Hall"
    updated = client.put(url, json={**BODY, "venue": "Home", "time": ""}, headers=headers).get_json()["ceremony"]
    assert updated["venue"] == "Home" and updated["time"] is None
    assert client.delete(url, headers=headers).status_code == 200
    assert client.get(url, headers=headers).status_code == 404
    with app.app_context():
        assert Ceremony.query.count() == 2


def test_validation_and_duplicate_names(client):
    headers = couple_headers(client)
    bad = client.post("/api/ceremonies", json={"name": "", "date": "nope", "time": "25:99"}, headers=headers)
    assert bad.status_code == 400 and set(bad.get_json()["errors"]) == {"name", "date", "time"}
    assert client.post("/api/ceremonies", data="not json", headers=headers).status_code == 400

    client.post("/api/ceremonies", json=BODY, headers=headers)
    again = client.post("/api/ceremonies", json={**BODY, "name": "  mehendi   NIGHT "}, headers=headers)
    assert again.status_code == 400 and "name" in again.get_json()["errors"]


def test_standard_set_and_single_template(app, client):
    headers = couple_headers(client)
    assert len(client.get("/api/ceremony-templates", headers=headers).get_json()["templates"]) >= 3
    first = client.post("/api/ceremonies/standard", headers=headers)
    assert first.status_code == 201 and len(first.get_json()["added"]) == 3
    assert client.post("/api/ceremonies/standard", headers=headers).status_code == 200   # nothing new

    with app.app_context():
        template_id = CeremonyTemplate.query.filter_by(name="Mehendi Night").one().id
    added = client.post(f"/api/ceremony-templates/{template_id}/add", headers=headers)
    assert added.status_code == 201 and added.get_json()["ceremony"]["name"] == "Mehendi Night"
    assert client.post("/api/ceremony-templates/9999/add", headers=headers).status_code == 404


def test_couples_cannot_reach_each_others_functions(app, client):
    mine = couple_headers(client)
    ceremony_id = client.post("/api/ceremonies", json=BODY, headers=mine).get_json()["ceremony"]["id"]
    logout(client)
    make_couple(client, email="other@example.com")
    logout(client)
    other = token_for(client, "other@example.com")
    url = f"/api/ceremonies/{ceremony_id}"
    assert client.get(url, headers=other).status_code == 404
    assert client.put(url, json=BODY, headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    with app.app_context():
        assert db.session.get(Ceremony, ceremony_id) is not None


def test_family_link_over_the_api(client):
    headers = couple_headers(client)
    client.post("/api/ceremonies", json=BODY, headers=headers)
    shared = client.post("/api/timeline/share", headers=headers).get_json()
    token = shared["token"]
    assert len(token) >= 24 and token in shared["page_url"]

    page = client.get(f"/api/schedule/{token}")                      # no token header, no login
    assert page.status_code == 200 and page.get_json()["ceremonies"][0]["name"] == "Mehendi Night"
    assert client.get("/api/schedule/wrong-token").status_code == 404

    assert client.delete("/api/timeline/share", headers=headers).status_code == 200
    assert client.get(f"/api/schedule/{token}").status_code == 404
