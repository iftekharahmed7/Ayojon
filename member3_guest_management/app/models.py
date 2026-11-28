from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from .extensions import db, login_manager

ROLE_COUPLE = "couple"
ROLE_VENDOR = "vendor"
ROLE_ADMIN = "admin"
GUEST_GROUPS = ["Family", "Friends", "Colleagues", "Relatives", "VIP", "Neighbours"]

class User(db.Model, UserMixin):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(160), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=ROLE_COUPLE)
    wedding_project = db.relationship("WeddingProject", back_populates="owner", uselist=False,
                                      cascade="all, delete-orphan")

    def set_password(self, raw_password):
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_couple(self):
        return self.role == ROLE_COUPLE

class WeddingProject(db.Model):
    __tablename__ = "wedding_projects"
    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    title = db.Column(db.String(160), nullable=False, default="Our Wedding")
    guest_count = db.Column(db.Integer, nullable=False, default=0)
    owner = db.relationship("User", back_populates="wedding_project")
    guests = db.relationship("Guest", back_populates="project", cascade="all, delete-orphan")

class Guest(db.Model):
    __tablename__ = "guests"
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("wedding_projects.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    group = db.Column(db.String(40), nullable=False, default="Friends")
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
    )
    project = db.relationship("WeddingProject", back_populates="guests")

@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None
