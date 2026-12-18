"""Module 1, feature 3: guest list management."""
import base64
import io
import secrets

import qrcode

from flask import abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func, or_

from .. import constants as c
from ..extensions import db
from ..models import Guest, utcnow
from ..utils import clean, escape_like, is_htmx, normalise_phone
from . import bp, current_project


def sync_guest_count(project):
    """Live headcount: copy the number of guests on the list into the wedding project."""
    project.guest_count = Guest.query.filter_by(project_id=project.id).count()


def _filters():
    """Search text and group filter, from the URL or from the form that was posted."""
    q = clean(request.values.get("q"), 80)
    group = request.values.get("group", "")
    if group not in c.GUEST_GROUP_LABELS:
        group = ""
    return q, group


def _guest_context(form=None, errors=None, focus_name=False):
    project = current_project()
    q, group = _filters()

    query = Guest.query.filter_by(project_id=project.id)
    if group:
        query = query.filter(Guest.group == group)
    if q:
        pattern = f"%{escape_like(q)}%"
        query = query.filter(or_(Guest.name.ilike(pattern, escape="\\"),
                                 Guest.phone.ilike(pattern, escape="\\")))
    guests = query.order_by(func.lower(Guest.name), Guest.id).all()

    rows = (db.session.query(Guest.group, func.count(Guest.id))
            .filter(Guest.project_id == project.id).group_by(Guest.group).all())
    group_counts = {key: 0 for key, _label in c.GUEST_GROUPS}
    group_counts.update(dict(rows))

    return {
        "project": project, "guests": guests, "q": q, "group": group,
        "group_counts": group_counts, "headcount": sum(group_counts.values()),
        "form": form or {}, "errors": errors or {}, "focus_name": focus_name,
    }


def _read_guest_form(errors):
    name = clean(request.form.get("name"), 120)
    raw_phone = clean(request.form.get("phone"), 30)
    phone = normalise_phone(raw_phone) if raw_phone else None
    guest_group = request.form.get("guest_group", "")
    if len(name) < 2:
        errors["name"] = "Enter the guest's name."
    if raw_phone and phone is None:
        errors["phone"] = "Enter a valid phone number or leave it empty."
    if guest_group not in c.GUEST_GROUP_LABELS:
        errors["guest_group"] = "Choose a group."
    return name, phone, guest_group


def _my_guest_or_404(guest_id):
    guest = db.session.get(Guest, guest_id)
    if guest is None or guest.project_id != current_project().id:
        abort(404)  # also hides other couples' guests
    return guest


def _back_to_list():
    q, group = _filters()
    return redirect(url_for("couple.guests", q=q or None, group=group or None))


@bp.route("/guests")
def guests():
    context = _guest_context()
    if is_htmx():
        # Search box and group filter only refresh the table and the headcount.
        return render_template("couple/_guest_list.html", **context)
    return render_template("couple/guests.html", **context)


@bp.route("/guests/add", methods=["POST"])
def guest_add():
    project = current_project()
    errors = {}
    name, phone, guest_group = _read_guest_form(errors)
    if not errors and project.guest_count >= c.MAX_GUESTS_PER_PROJECT:
        errors["name"] = f"The guest list is limited to {c.MAX_GUESTS_PER_PROJECT} guests."

    if not errors:
        db.session.add(Guest(project=project, name=name, phone=phone, group=guest_group))
        db.session.flush()
        sync_guest_count(project)
        db.session.commit()

    if is_htmx():
        # Keep the chosen group so several guests from the same side can be added quickly.
        form = dict(request.form) if errors else {"guest_group": guest_group}
        return render_template("couple/_guest_panel.html",
                               **_guest_context(form=form, errors=errors, focus_name=True))
    if errors:
        flash(next(iter(errors.values())), "danger")
    else:
        flash(f"{name} added to the guest list.", "success")
    return _back_to_list()


@bp.route("/guests/<int:guest_id>/edit", methods=["GET", "POST"])
def guest_edit(guest_id):
    guest = _my_guest_or_404(guest_id)
    errors = {}
    form = {"name": guest.name, "phone": guest.phone or "", "guest_group": guest.group}
    if request.method == "POST":
        name, phone, guest_group = _read_guest_form(errors)
        form = dict(request.form)
        if not errors:
            guest.name, guest.phone, guest.group = name, phone, guest_group
            db.session.commit()
            flash(f"{name} updated.", "success")
            return redirect(url_for("couple.guests"))
    return render_template("couple/guest_form.html", guest=guest, form=form, errors=errors)


@bp.route("/guests/<int:guest_id>/delete", methods=["POST"])
def guest_delete(guest_id):
    guest = _my_guest_or_404(guest_id)
    project = current_project()
    name = guest.name
    db.session.delete(guest)
    db.session.flush()
    sync_guest_count(project)
    db.session.commit()

    if is_htmx():
        return render_template("couple/_guest_list.html", **_guest_context())
    flash(f"{name} removed from the guest list.", "success")
    return _back_to_list()


@bp.route("/guests/qr-codes")
def guest_qr_codes():
    """Generate printable QR codes and show attendance totals."""
    project = current_project()
    guests = Guest.query.filter_by(project_id=project.id).order_by(Guest.name).all()

    changed = False
    for guest in guests:
        if not guest.qr_token:
            guest.qr_token = secrets.token_urlsafe(32)
            changed = True
    if changed:
        db.session.commit()

    qr_guests = []
    for guest in guests:
        checkin_url = url_for(
            "couple.guest_check_in", token=guest.qr_token, _external=True
        )
        qr = qrcode.make(checkin_url)
        buffer = io.BytesIO()
        qr.save(buffer, format="PNG")
        image = base64.b64encode(buffer.getvalue()).decode("ascii")
        qr_guests.append({
            "guest": guest,
            "qr_image": f"data:image/png;base64,{image}"
        })

    checked_in = sum(1 for guest in guests if guest.checked_in_at)
    return render_template(
        "couple/guest_qr_codes.html",
        project=project,
        qr_guests=qr_guests,
        total=len(guests),
        checked_in=checked_in,
        remaining=len(guests) - checked_in,
    )


@bp.route("/guests/check-in/<token>", methods=["GET", "POST"])
def guest_check_in(token):
    """Check in a guest using their private QR token."""
    project = current_project()
    guest = Guest.query.filter_by(
        project_id=project.id, qr_token=token
    ).first_or_404()

    if request.method == "POST":
        if not guest.checked_in_at:
            guest.checked_in_at = utcnow()
            db.session.commit()
            flash(f"{guest.name} checked in successfully.", "success")
        else:
            flash(f"{guest.name} has already checked in.", "info")
        return redirect(url_for("couple.guest_qr_codes"))

    return render_template("couple/guest_check_in.html", guest=guest)
