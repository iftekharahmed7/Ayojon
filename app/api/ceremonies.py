"""Feature 04: Ceremony Templates & Timeline (REST API).

    GET    /api/ceremony-templates            ready-made functions a couple can add
    GET    /api/ceremonies                    the whole timeline, in date and time order
    POST   /api/ceremonies                    add a function
    POST   /api/ceremonies/standard           add gaye holud, main ceremony and reception
    GET    /api/ceremonies/<id>               one function
    PUT    /api/ceremonies/<id>               change a function
    DELETE /api/ceremonies/<id>               remove a function
    POST   /api/ceremony-templates/<id>/add   add one template to the timeline
    POST   /api/timeline/share                make the view-only family link
    DELETE /api/timeline/share                switch the family link off
    GET    /api/schedule/<token>              the shared schedule (no login needed)

Couples only. The checks and the saved data are the same as the web pages use.
"""
import secrets

from flask import g, jsonify, url_for

from .. import constants as c
from ..couple import ceremonies as web          # the web page code: ordering, limits, template dates
from ..extensions import db
from ..models import Ceremony, CeremonyTemplate, WeddingProject
from ..utils import clean, clean_multiline, parse_date, parse_time
from . import NO_JSON, bp, error, json_body, project_required, validation_error

# Card colour and city exist only when the timeline has them (the card-style timeline).
HAS_STYLE = hasattr(Ceremony, "color") and hasattr(Ceremony, "city") and hasattr(web, "COLOR_KEYS")


# ----- how each record looks in JSON ---------------------------------------
def ceremony_json(ceremony):
    data = {
        "id": ceremony.id,
        "name": ceremony.name,
        "date": ceremony.date.isoformat(),
        "time": ceremony.time.strftime("%H:%M") if ceremony.time else None,
        "venue": ceremony.venue,
        "notes": ceremony.notes,
    }
    if HAS_STYLE:
        data["city"] = ceremony.city
        data["color"] = ceremony.color
    return data


def template_json(template):
    return {
        "id": template.id,
        "name": template.name,
        "description": template.description,
        "days_from_wedding": template.offset_days,   # -2 = two days before the wedding day
        "default_time": template.default_time.strftime("%H:%M") if template.default_time else None,
        "is_standard": template.is_core,
    }


def timeline_json(project):
    return [ceremony_json(ceremony) for ceremony in web.ordered_ceremonies(project)]


def my_ceremony(ceremony_id):
    """The function with this id, only if it is on the logged-in couple's timeline."""
    ceremony = db.session.get(Ceremony, ceremony_id)
    return ceremony if ceremony is not None and ceremony.project_id == g.project.id else None


def read_ceremony_form(errors, form, exclude_id=None):
    """Check the JSON body. Problems go into `errors`, one message per field."""
    name = clean(form.get("name"), 120)
    raw_date = (form.get("date") or "").strip()
    date = parse_date(raw_date)
    raw_time = (form.get("time") or "").strip()
    time = parse_time(raw_time)
    if len(name) < 2:
        errors["name"] = "Enter a name for the function."
    else:
        same_name = Ceremony.query.filter(Ceremony.project_id == g.project.id,
                                          db.func.lower(Ceremony.name) == name.lower())
        if exclude_id is not None:
            same_name = same_name.filter(Ceremony.id != exclude_id)
        if same_name.first() is not None:
            errors["name"] = "You already have a function with this name. Try adding (Bride) or (Groom)."
    if date is None:
        errors["date"] = "Use the format YYYY-MM-DD."
    if raw_time and time is None:
        errors["time"] = "Use the format HH:MM (24 hour) or leave it empty."
    data = {"name": name, "date": date, "time": time,
            "venue": clean(form.get("venue"), 200), "notes": clean_multiline(form.get("notes"), 1000)}
    if HAS_STYLE:
        color = (form.get("color") or "").strip() or web.DEFAULT_COLOR
        if color not in web.COLOR_KEYS:
            errors["color"] = "Choose one of: " + ", ".join(web.COLOR_KEYS) + "."
        data["color"] = color
        data["city"] = clean(form.get("city"), 80)
    return data


def has_room():
    return Ceremony.query.filter_by(project_id=g.project.id).count() < web.MAX_FUNCTIONS


def too_many():
    return error(f"A timeline can hold up to {web.MAX_FUNCTIONS} functions.", 409)


# ----- templates -------------------------------------------------------------
@bp.route("/ceremony-templates", methods=["GET"])
@project_required
def list_ceremony_templates():
    """The ready-made functions (gaye holud, mehendi night, reception ...)."""
    templates = (CeremonyTemplate.query.filter_by(active=True)
                 .order_by(CeremonyTemplate.offset_days, CeremonyTemplate.id).all())
    return jsonify(templates=[template_json(t) for t in templates])


@bp.route("/ceremony-templates/<int:template_id>/add", methods=["POST"])
@project_required
def add_ceremony_from_template(template_id):
    """Put one template on the timeline. The date is placed around the wedding day."""
    template = db.session.get(CeremonyTemplate, template_id)
    if template is None or not template.active:
        return error("Template not found.", 404)
    if not has_room():
        return too_many()
    ceremony = web._from_template(g.project, template)
    db.session.add(ceremony)
    db.session.commit()
    return jsonify(message=f"{template.name} added. Set the venue and time.",
                   ceremony=ceremony_json(ceremony)), 201


# ----- timeline --------------------------------------------------------------
@bp.route("/ceremonies", methods=["GET"])
@project_required
def list_ceremonies():
    """Every function in date order (no time comes last that day)."""
    return jsonify(wedding_date=g.project.wedding_date.isoformat(),
                   count=len(g.project.ceremonies), ceremonies=timeline_json(g.project))


@bp.route("/ceremonies", methods=["POST"])
@project_required
def create_ceremony():
    """Add a function. Name and date are needed; time, venue and notes are optional."""
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    data = read_ceremony_form(errors, form)
    if errors:
        return validation_error(errors)
    if not has_room():
        return too_many()
    ceremony = Ceremony(project=g.project, **data)
    db.session.add(ceremony)
    db.session.commit()
    return jsonify(message="Function added to the timeline.", ceremony=ceremony_json(ceremony)), 201


@bp.route("/ceremonies/standard", methods=["POST"])
@project_required
def add_standard_ceremonies():
    """Add the standard set in one call. Functions that are already there are skipped."""
    existing = {ceremony.name for ceremony in g.project.ceremonies}
    added = []
    for template in CeremonyTemplate.query.filter_by(active=True, is_core=True).all():
        if template.name not in existing and len(existing) + len(added) < web.MAX_FUNCTIONS:
            ceremony = web._from_template(g.project, template)
            db.session.add(ceremony)
            added.append(ceremony)
    db.session.commit()
    message = f"{len(added)} functions added." if added else "The standard functions are already on your timeline."
    return jsonify(message=message, added=[ceremony_json(ceremony) for ceremony in added],
                   ceremonies=timeline_json(g.project)), 201 if added else 200


@bp.route("/ceremonies/<int:ceremony_id>", methods=["GET"])
@project_required
def get_ceremony(ceremony_id):
    ceremony = my_ceremony(ceremony_id)
    if ceremony is None:
        return error("Function not found.", 404)
    return jsonify(ceremony=ceremony_json(ceremony))


@bp.route("/ceremonies/<int:ceremony_id>", methods=["PUT"])
@project_required
def update_ceremony(ceremony_id):
    """Change a function. Send all its fields, like the edit form: anything left out is cleared."""
    ceremony = my_ceremony(ceremony_id)
    if ceremony is None:
        return error("Function not found.", 404)
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    data = read_ceremony_form(errors, form, exclude_id=ceremony.id)
    if errors:
        return validation_error(errors)
    for field, value in data.items():
        setattr(ceremony, field, value)
    db.session.commit()
    return jsonify(message="Function updated.", ceremony=ceremony_json(ceremony))


@bp.route("/ceremonies/<int:ceremony_id>", methods=["DELETE"])
@project_required
def delete_ceremony(ceremony_id):
    ceremony = my_ceremony(ceremony_id)
    if ceremony is None:
        return error("Function not found.", 404)
    db.session.delete(ceremony)
    db.session.commit()
    return jsonify(message="Function removed from the timeline.", count=len(g.project.ceremonies))


# ----- view-only family link -------------------------------------------------
@bp.route("/timeline/share", methods=["POST"])
@project_required
def share_timeline():
    """Make the family link. Calling it again makes a new link and switches the old one off."""
    g.project.share_token = secrets.token_urlsafe(24)
    db.session.commit()
    token = g.project.share_token
    return jsonify(message="Family link is ready. Anyone with the link can view the schedule, not change it.",
                   token=token,
                   page_url=url_for("main.shared_schedule", token=token, _external=True),
                   api_url=url_for("api.shared_schedule_json", token=token, _external=True)), 201


@bp.route("/timeline/share", methods=["DELETE"])
@project_required
def unshare_timeline():
    g.project.share_token = None
    db.session.commit()
    return jsonify(message="Family link switched off.")


@bp.route("/schedule/<token>", methods=["GET"])
def shared_schedule_json(token):
    """The family view: no login, read-only."""
    project = WeddingProject.query.filter_by(share_token=token).first()
    if project is None:
        return error("This link is not valid any more.", 404)
    return jsonify(title=project.title, city=project.city, wedding_date=project.wedding_date.isoformat(),
                   ceremonies=timeline_json(project))
