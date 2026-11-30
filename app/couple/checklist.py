"""Module 1, feature 2: the wedding checklist."""
from flask import abort, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..models import ChecklistTask, utcnow
from ..services.checklist import checklist_progress, group_tasks
from ..utils import clean, is_htmx, parse_date, today_bd
from . import bp, current_project


def _my_task_or_404(task_id):
    task = db.session.get(ChecklistTask, task_id)
    if task is None or task.project_id != current_project().id:
        abort(404)  # also hides other couples' tasks
    return task


def _checklist_context(task_error=None):
    project = current_project()
    tasks = ChecklistTask.query.filter_by(project_id=project.id).all()
    done, total, percent = checklist_progress(tasks)
    return {
        "project": project, "groups": group_tasks(tasks), "done": done, "total": total,
        "percent": percent, "task_error": task_error,
    }


def _respond(message=None, category="success", task_error=None):
    """HTMX gets just the checklist area back; a normal form post gets a redirect."""
    if is_htmx():
        return render_template("couple/_checklist_area.html", **_checklist_context(task_error))
    if task_error:
        flash(task_error, "danger")
    elif message:
        flash(message, category)
    return redirect(url_for("couple.checklist"))


@bp.route("/checklist")
def checklist():
    return render_template("couple/checklist.html", **_checklist_context())


@bp.route("/checklist/add", methods=["POST"])
def checklist_add():
    title = clean(request.form.get("title"), 200)
    raw_date = (request.form.get("due_date") or "").strip()
    due_date = parse_date(raw_date)
    if not title:
        return _respond(task_error="Enter what needs to be done.")
    if raw_date and due_date is None:
        return _respond(task_error="That deadline is not a valid date.")

    db.session.add(ChecklistTask(project=current_project(), title=title, due_date=due_date))
    db.session.commit()
    return _respond("Task added.")


@bp.route("/checklist/<int:task_id>/toggle", methods=["POST"])
def checklist_toggle(task_id):
    task = _my_task_or_404(task_id)
    task.is_done = not task.is_done
    task.completed_at = utcnow() if task.is_done else None
    db.session.commit()
    return _respond()


@bp.route("/checklist/<int:task_id>/edit", methods=["GET", "POST"])
def checklist_edit(task_id):
    task = _my_task_or_404(task_id)
    errors = {}
    form = {"title": task.title, "due_date": task.due_date.isoformat() if task.due_date else ""}
    if request.method == "POST":
        title = clean(request.form.get("title"), 200)
        raw_date = (request.form.get("due_date") or "").strip()
        due_date = parse_date(raw_date)
        form = {"title": title, "due_date": raw_date}
        if not title:
            errors["title"] = "Enter what needs to be done."
        if raw_date and due_date is None:
            errors["due_date"] = "Enter a valid date or leave it empty."
        if not errors:
            if due_date != task.due_date:
                task.date_locked = True  # the couple chose this deadline; do not move it again
            task.title, task.due_date = title, due_date
            db.session.commit()
            flash("Task updated.", "success")
            return redirect(url_for("couple.checklist"))
    return render_template("couple/task_form.html", task=task, form=form, errors=errors,
                           today=today_bd())


@bp.route("/checklist/<int:task_id>/delete", methods=["POST"])
def checklist_delete(task_id):
    task = _my_task_or_404(task_id)
    db.session.delete(task)
    db.session.commit()
    return _respond("Task deleted.")
