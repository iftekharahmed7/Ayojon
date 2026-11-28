"""Create a local demo couple and wedding project. Safe to run repeatedly."""
from app import create_app
from app.extensions import db
from app.models import User, WeddingProject

DEMO_EMAIL = "couple@ayyojon.local"
DEMO_PASSWORD = "AyyojonDemo123!"

app = create_app()
with app.app_context():
    db.create_all()
    user = User.query.filter_by(email=DEMO_EMAIL).first()
    if user is None:
        user = User(name="Demo Couple", email=DEMO_EMAIL, role="couple")
        user.set_password(DEMO_PASSWORD)
        db.session.add(user)
        db.session.flush()
    if user.wedding_project is None:
        user.wedding_project = WeddingProject(title="Demo Wedding")
    db.session.commit()
    print(f"Demo login: {DEMO_EMAIL} / {DEMO_PASSWORD}")
