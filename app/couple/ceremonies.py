"""Module 1, feature 4: ceremony templates and the wedding timeline."""
import secrets
from datetime import timedelta

from flask import abort, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..models import Ceremony, CeremonyTemplate
from ..utils import clean, clean_multiline, parse_date, parse_time
from . import bp, current_project

MAX_FUNCTIONS = 30


def _my_ceremony_or_404(ceremony_id):
    ceremony = db.session.get(Ceremony, ceremony_id)
    if ceremony is None or ceremony.project_id != current_project().id:
        abort(404)  # also hides other couples' functions
    return ceremony


def ordered_ceremonies(project):
    """Chronological order: by date, then time. Functions without a time come last that day."""
    return (
        Ceremony.query.filter_by(project_id=project.id)
        .order_by(Ceremony.date, Ceremony.time.is_(None), Ceremony.time, Ceremony.id).all()
    )


def _has_room(project):
    if Ceremony.query.filter_by(project_id=project.id).count() >= MAX_FUNCTIONS:
        flash(f"A timeline can hold up to {MAX_FUNCTIONS} functions.", "danger")
        return False
    return True


def _from_template(project, template):
    return Ceremony(
        project=project,
        name=template.name,
        date=project.wedding_date + timedelta(days=template.offset_days),
        time=template.default_time,
    )


@bp.route("/timeline")
def timeline():
    project = current_project()
    ceremonies = ordered_ceremonies(project)
    templates = (CeremonyTemplate.query.filter_by(active=True)
                 .order_by(CeremonyTemplate.offset_days, CeremonyTemplate.id).all())
    used_names = {ceremony.name for ceremony in ceremonies}
    share_url = (url_for("main.shared_schedule", token=project.share_token, _external=True)
                 if project.share_token else None)
    return render_template("couple/timeline.html", project=project, ceremonies=ceremonies,
                           templates=templates, used_names=used_names, share_url=share_url)


@bp.route("/timeline/add-standard", methods=["POST"])
def ceremony_add_core():
    """Add the standard set (gaye holud, main ceremony, reception) in one click."""
    project = current_project()
    existing = {ceremony.name for ceremony in project.ceremonies}
    added = 0
    for template in CeremonyTemplate.query.filter_by(active=True, is_core=True).all():
        if template.name not in existing and len(existing) + added < MAX_FUNCTIONS:
            db.session.add(_from_template(project, template))
            added += 1
    db.session.commit()
    if added:
        flash(f"{added} functions added. Set the venue and time for each one.", "success")
    else:
        flash("The standard functions are already on your timeline.", "info")
    return redirect(url_for("couple.timeline"))


@bp.route("/timeline/add-template/<int:template_id>", methods=["POST"])
def ceremony_from_template(template_id):
    project = current_project()
    template = db.session.get(CeremonyTemplate, template_id)
    if template is None or not template.active:
        abort(404)
    if _has_room(project):
        db.session.add(_from_template(project, template))
        db.session.commit()
        flash(f"{template.name} added. Set the venue and time.", "success")
    return redirect(url_for("couple.timeline"))


def _read_ceremony_form(errors):
    name = clean(request.form.get("name"), 120)
    date = parse_date(request.form.get("date"))
    raw_time = (request.form.get("time") or "").strip()
    time = parse_time(raw_time)
    venue = clean(request.form.get("venue"), 200)
    notes = clean_multiline(request.form.get("notes"), 1000)
    if len(name) < 2:
        errors["name"] = "Enter a name for the function."
    if date is None:
        errors["date"] = "Choose the date."
    if raw_time and time is None:
        errors["time"] = "Enter a valid time or leave it empty."
    return name, date, time, venue, notes


@bp.route("/timeline/new", methods=["GET", "POST"])
def ceremony_new():
    project = current_project()
    errors = {}
    form = {"date": project.wedding_date.isoformat()}
    if request.method == "POST":
        name, date, time, venue, notes = _read_ceremony_form(errors)
        form = dict(request.form)
        if not errors and _has_room(project):
            db.session.add(Ceremony(project=project, name=name, date=date, time=time,
                                    venue=venue, notes=notes))
            db.session.commit()
            flash(f"{name} added to the timeline.", "success")
            return redirect(url_for("couple.timeline"))
    return render_template("couple/ceremony_form.html", ceremony=None, form=form, errors=errors)


@bp.route("/timeline/<int:ceremony_id>/edit", methods=["GET", "POST"])
def ceremony_edit(ceremony_id):
    ceremony = _my_ceremony_or_404(ceremony_id)
    errors = {}
    form = {
        "name": ceremony.name, "date": ceremony.date.isoformat(),
        "time": ceremony.time.strftime("%H:%M") if ceremony.time else "",
        "venue": ceremony.venue, "notes": ceremony.notes,
    }
    if request.method == "POST":
        name, date, time, venue, notes = _read_ceremony_form(errors)
        form = dict(request.form)
        if not errors:
            ceremony.name, ceremony.date, ceremony.time = name, date, time
            ceremony.venue, ceremony.notes = venue, notes
            db.session.commit()
            flash(f"{name} updated.", "success")
            return redirect(url_for("couple.timeline"))
    return render_template("couple/ceremony_form.html", ceremony=ceremony, form=form, errors=errors)


@bp.route("/timeline/<int:ceremony_id>/delete", methods=["POST"])
def ceremony_delete(ceremony_id):
    ceremony = _my_ceremony_or_404(ceremony_id)
    name = ceremony.name
    db.session.delete(ceremony)
    db.session.commit()
    flash(f"{name} removed from the timeline.", "success")
    return redirect(url_for("couple.timeline"))


# ----- read-only link so both families can view the schedule ---------------
@bp.route("/timeline/share", methods=["POST"])
def timeline_share():
    """Create the family link. Running it again makes a new link and switches the old one off."""
    project = current_project()
    project.share_token = secrets.token_urlsafe(24)
    db.session.commit()
    flash("Family link is ready. Anyone with the link can view the schedule, but not change it.",
          "success")
    return redirect(url_for("couple.timeline"))


@bp.route("/timeline/unshare", methods=["POST"])
def timeline_unshare():
    project = current_project()
    project.share_token = None
    db.session.commit()
    flash("Family link switched off.", "success")
    return redirect(url_for("couple.timeline"))
