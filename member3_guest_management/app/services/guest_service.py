from sqlalchemy import func
from ..extensions import db
from ..models import GUEST_GROUPS, Guest

def validate_guest(name, phone, group):
    errors = {}
    name = (name or "").strip()
    phone = (phone or "").strip().replace(" ", "")
    group = (group or "").strip()
    if len(name) < 2:
        errors["name"] = "Please enter the guest's name (at least 2 characters)."
    elif len(name) > 120:
        errors["name"] = "Name is too long (120 characters max)."
    digits = phone.lstrip("+")
    if not digits.isdigit() or not 7 <= len(digits) <= 15:
        errors["phone"] = "Enter a valid phone number (7–15 digits)."
    if group not in GUEST_GROUPS:
        errors["group"] = "Choose one of the listed groups."
    return {"name": name, "phone": phone, "group": group}, errors

def sync_guest_count(project):
    project.guest_count = Guest.query.filter_by(project_id=project.id).count()

def add_guest(project, data):
    guest = Guest(project_id=project.id, **data)
    db.session.add(guest)
    db.session.flush()
    sync_guest_count(project)
    db.session.commit()
    return guest

def update_guest(guest, data):
    for key, value in data.items():
        setattr(guest, key, value)
    db.session.commit()

def delete_guest(guest):
    project = guest.project
    db.session.delete(guest)
    db.session.flush()
    sync_guest_count(project)
    db.session.commit()

def search_guests(project, query="", group=""):
    statement = Guest.query.filter_by(project_id=project.id)
    if query.strip():
        statement = statement.filter(Guest.name.ilike(f"%{query.strip()}%"))
    if group:
        statement = statement.filter(Guest.group == group)
    return statement.order_by(Guest.name.asc()).all()

def group_counts(project):
    rows = (db.session.query(Guest.group, func.count(Guest.id))
            .filter(Guest.project_id == project.id).group_by(Guest.group).all())
    counts = {group: 0 for group in GUEST_GROUPS}
    counts.update(dict(rows))
    return counts
