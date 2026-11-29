import pytest
from app import create_app
from app.extensions import db
from app.models import User, WeddingProject
from config import TestConfig

@pytest.fixture()
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture()
def client(app):
    return app.test_client()

@pytest.fixture()
def world(app):
    couple = User(name="Couple One", email="one@test.local", role="couple")
    couple.set_password("Password123!")
    vendor = User(name="Vendor", email="vendor@test.local", role="vendor")
    vendor.set_password("Password123!")
    other = User(name="Couple Two", email="two@test.local", role="couple")
    other.set_password("Password123!")
    db.session.add_all([couple, vendor, other])
    db.session.flush()
    p1 = WeddingProject(owner_id=couple.id, title="Wedding One")
    p2 = WeddingProject(owner_id=other.id, title="Wedding Two")
    db.session.add_all([p1, p2])
    db.session.commit()
    return {"couple": couple, "vendor": vendor, "other": other, "p1": p1, "p2": p2}

def login(client, email):
    return client.post("/login", data={"email": email, "password": "Password123!"})
