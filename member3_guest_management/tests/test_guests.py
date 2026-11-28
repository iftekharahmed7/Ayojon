from app.extensions import db
from app.models import Guest
from tests.conftest import login

def add(client, name="Karim Uddin", phone="01711111111", group="Family"):
    return client.post("/guests/add", data={"name": name, "phone": phone, "group": group})

def test_crud_and_count(client, world):
    login(client, "one@test.local")
    assert add(client).status_code == 302
    guest = Guest.query.first()
    assert world["p1"].guest_count == 1
    client.post(f"/guests/{guest.id}/edit", data={"name":"Karim Updated","phone":"01822222222","group":"VIP"})
    assert Guest.query.first().name == "Karim Updated"
    assert world["p1"].guest_count == 1
    client.post(f"/guests/{guest.id}/delete")
    db.session.refresh(world["p1"])
    assert Guest.query.count() == 0 and world["p1"].guest_count == 0

def test_search_and_filter(client, world):
    login(client, "one@test.local")
    add(client, "Karim Uddin", "01711111111", "Family")
    add(client, "Rina Das", "01822222222", "Friends")
    assert b"Rina Das" in client.get("/guests/?q=rina").data
    response = client.get("/guests/?group=Family")
    assert b"Karim Uddin" in response.data and b"Rina Das" not in response.data

def test_validation(client, world):
    login(client, "one@test.local")
    add(client, "", "abc", "Invalid")
    assert Guest.query.count() == 0
    assert world["p1"].guest_count == 0

def test_project_isolation(client, world):
    foreign = Guest(project_id=world["p2"].id, name="Private Guest", phone="01711111111", group="Family")
    db.session.add(foreign); db.session.commit()
    login(client, "one@test.local")
    assert client.post(f"/guests/{foreign.id}/delete").status_code == 404
    assert Guest.query.count() == 1

def test_vendor_forbidden(client, world):
    login(client, "vendor@test.local")
    assert client.get("/guests/").status_code == 403

def test_requires_login(client):
    response = client.get("/guests/")
    assert response.status_code == 302 and "/login" in response.location
