from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from ..models import Guest, GUEST_GROUPS
from ..services import guest_service as service

bp = Blueprint("guests", __name__, url_prefix="/guests")

def couple_project():
    if not current_user.is_couple:
        abort(403)
    project = current_user.wedding_project
    if project is None:
        abort(403, "Your account does not have a wedding project yet.")
    return project

def owned_guest(guest_id, project):
    guest = Guest.query.filter_by(id=guest_id, project_id=project.id).first()
    if guest is None:
        abort(404)
    return guest

def page_context(project, q="", group=""):
    guests = service.search_guests(project, q, group)
    return dict(project=project, guests=guests, counts=service.group_counts(project),
                q=q, selected_group=group, groups=GUEST_GROUPS)

@bp.get("/")
@login_required
def index():
    project = couple_project()
    return render_template("guests/index.html",
                           **page_context(project, request.args.get("q", ""),
                                          request.args.get("group", "")))

@bp.post("/add")
@login_required
def add():
    project = couple_project()
    data, errors = service.validate_guest(request.form.get("name"), request.form.get("phone"),
                                          request.form.get("group"))
    if errors:
        for message in errors.values():
            flash(message, "danger")
    else:
        service.add_guest(project, data)
        flash("Guest added successfully.", "success")
    return redirect(url_for("guests.index"))

@bp.post("/<int:guest_id>/edit")
@login_required
def edit(guest_id):
    project = couple_project()
    guest = owned_guest(guest_id, project)
    data, errors = service.validate_guest(request.form.get("name"), request.form.get("phone"),
                                          request.form.get("group"))
    if errors:
        for message in errors.values():
            flash(message, "danger")
    else:
        service.update_guest(guest, data)
        flash("Guest updated successfully.", "success")
    return redirect(url_for("guests.index"))

@bp.post("/<int:guest_id>/delete")
@login_required
def delete(guest_id):
    project = couple_project()
    guest = owned_guest(guest_id, project)
    service.delete_guest(guest)
    flash("Guest deleted.", "success")
    return redirect(url_for("guests.index"))
