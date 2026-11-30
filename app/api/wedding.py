"""Feature 02: Wedding Project Setup & Auto Checklist."""
from flask import g, jsonify

from .. import constants as c
from ..couple.project import read_project_form
from ..extensions import db
from ..models import ChecklistTask, WeddingProject, utcnow
from ..services.checklist import build_checklist, checklist_progress, reschedule_checklist
from ..utils import clean, log_activity, parse_date, today_bd
from . import NO_JSON, bp, error, json_body, project_required, token_required, validation_error


# ----- how each record looks in JSON ---------------------------------------
def project_json(project):
    return {
        "id": project.id,
        "title": project.title,
        "wedding_date": project.wedding_date.isoformat(),
        "days_left": (project.wedding_date - today_bd()).days,
        "city": project.city,
        "tradition": project.tradition,
        "expected_guest_count": project.expected_guest_count,
        "guest_count": project.guest_count,
        "total_budget": float(project.total_budget),
    }


def task_json(task):
    return {
        "id": task.id,
        "title": task.title,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "is_done": task.is_done,
        "is_auto": task.is_auto,   # true = created by the system from the wedding date
    }


def progress_json(project):
    done, total, percent = checklist_progress(project.tasks)
    return {"done": done, "total": total, "percent": percent}


def my_task(task_id):
    """The task with this id, only if it belongs to the logged-in couple's project."""
    task = db.session.get(ChecklistTask, task_id)
    return task if task is not None and task.project_id == g.project.id else None


def read_task_form(errors, form):
    title = clean(form.get("title"), 200)
    raw_date = (form.get("due_date") or "").strip()
    due_date = parse_date(raw_date)
    if not title:
        errors["title"] = "Enter what needs to be done."
    if raw_date and due_date is None:
        errors["due_date"] = "Use the format YYYY-MM-DD or leave it empty."
    return title, due_date


# ----- wedding project --------------------------------------------------------
@bp.route("/project", methods=["POST"])
@token_required(c.ROLE_COUPLE)
def create_project():
    """Set up the wedding project. The checklist is built automatically,
    counted back from the wedding date."""
    if g.user.project is not None:
        return error("You already have a wedding project. Use PUT /api/project to change it.", 409)
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    data = read_project_form(errors, form=form, owner_name=g.user.name)
    if errors:
        return validation_error(errors)
    project = WeddingProject(owner=g.user, **data)
    db.session.add(project)
    task_count = build_checklist(project)
    log_activity("project.created", f"{project.title} ({project.city}, {project.wedding_date})", user=g.user)
    db.session.commit()
    return jsonify(message=f"Wedding project created with {task_count} checklist tasks.",
                   project=project_json(project), checklist=progress_json(project)), 201


@bp.route("/project", methods=["GET"])
@project_required
def get_project():
    """The couple's wedding project and how far the checklist is."""
    return jsonify(project=project_json(g.project), checklist=progress_json(g.project))


@bp.route("/project", methods=["PUT"])
@project_required
def update_project():
    """Change the wedding details. A new wedding date moves the open checklist
    deadlines and the timeline with it."""
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    project = g.project
    errors = {}
    data = read_project_form(errors, existing=project, form=form, owner_name=g.user.name)
    if errors:
        return validation_error(errors)
    old_date = project.wedding_date
    for field, value in data.items():
        setattr(project, field, value)
    moved = 0
    if project.wedding_date != old_date:
        moved = reschedule_checklist(project)
        for ceremony in project.ceremonies:
            ceremony.date = ceremony.date + (project.wedding_date - old_date)
    db.session.commit()
    return jsonify(message="Wedding project updated.", deadlines_moved=moved,
                   project=project_json(project))


# ----- checklist ---------------------------------------------------------------
@bp.route("/checklist", methods=["GET"])
@project_required
def list_tasks():
    """Every checklist task in deadline order, with the progress."""
    tasks = sorted(g.project.tasks, key=lambda t: (t.due_date is None, t.due_date, t.id))
    return jsonify(progress=progress_json(g.project), tasks=[task_json(task) for task in tasks])


@bp.route("/checklist", methods=["POST"])
@project_required
def create_task():
    """Add a custom task. The deadline is optional."""
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    title, due_date = read_task_form(errors, form)
    if errors:
        return validation_error(errors)
    task = ChecklistTask(project=g.project, title=title, due_date=due_date)
    db.session.add(task)
    db.session.commit()
    return jsonify(message="Task added.", task=task_json(task), progress=progress_json(g.project)), 201


@bp.route("/checklist/<int:task_id>", methods=["PUT"])
@project_required
def update_task(task_id):
    """Change a task's title and deadline."""
    task = my_task(task_id)
    if task is None:
        return error("Task not found.", 404)
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    title, due_date = read_task_form(errors, form)
    if errors:
        return validation_error(errors)
    if due_date != task.due_date:
        task.date_locked = True  # the couple chose this deadline; a new wedding date will not move it
    task.title, task.due_date = title, due_date
    db.session.commit()
    return jsonify(message="Task updated.", task=task_json(task))


@bp.route("/checklist/<int:task_id>/toggle", methods=["PATCH"])
@project_required
def toggle_task(task_id):
    """Mark a task as done, or as not done if it was already done."""
    task = my_task(task_id)
    if task is None:
        return error("Task not found.", 404)
    task.is_done = not task.is_done
    task.completed_at = utcnow() if task.is_done else None
    db.session.commit()
    return jsonify(message="Task marked as done." if task.is_done else "Task marked as not done.",
                   task=task_json(task), progress=progress_json(g.project))


@bp.route("/checklist/<int:task_id>", methods=["DELETE"])
@project_required
def delete_task(task_id):
    """Delete a task."""
    task = my_task(task_id)
    if task is None:
        return error("Task not found.", 404)
    db.session.delete(task)
    db.session.commit()
    return jsonify(message="Task deleted.", progress=progress_json(g.project))
