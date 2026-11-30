"""Auto checklist: tasks scheduled backwards from the wedding date."""
from datetime import timedelta

from sqlalchemy import or_

from ..extensions import db
from ..models import ChecklistTask, ChecklistTemplate
from ..utils import today_bd


def _due_date(wedding_date, days_before, today):
    """Wedding date minus N days. If that day has already passed, the task is due today."""
    due = wedding_date - timedelta(days=days_before)
    return max(due, today)


def build_checklist(project):
    """Copy the admin's task templates into a new project. Caller commits."""
    today = today_bd()
    templates = (
        ChecklistTemplate.query
        .filter(ChecklistTemplate.active.is_(True))
        .filter(or_(ChecklistTemplate.tradition.is_(None),
                    ChecklistTemplate.tradition == project.tradition))
        .order_by(ChecklistTemplate.days_before.desc(), ChecklistTemplate.id)
        .all()
    )
    for template in templates:
        db.session.add(ChecklistTask(
            project=project,
            title=template.title,
            due_date=_due_date(project.wedding_date, template.days_before, today),
            is_auto=True,
            days_before=template.days_before,
        ))
    return len(templates)


def reschedule_checklist(project):
    """After the wedding date changes, move the auto tasks that are still open.

    Tasks the couple finished, added themselves or gave their own deadline stay put.
    """
    today = today_bd()
    moved = 0
    for task in project.tasks:
        if task.is_auto and not task.is_done and not task.date_locked and task.days_before is not None:
            task.due_date = _due_date(project.wedding_date, task.days_before, today)
            moved += 1
    return moved


def checklist_progress(tasks):
    """Returns (done, total, percent)."""
    total = len(tasks)
    done = sum(1 for task in tasks if task.is_done)
    percent = round(done * 100 / total) if total else 0
    return done, total, percent


def group_tasks(tasks, today=None):
    """Split tasks into the sections shown on the checklist page."""
    today = today or today_bd()
    soon_limit = today + timedelta(days=30)
    groups = {"overdue": [], "soon": [], "later": [], "nodate": [], "done": []}
    for task in tasks:
        if task.is_done:
            groups["done"].append(task)
        elif task.due_date is None:
            groups["nodate"].append(task)
        elif task.due_date < today:
            groups["overdue"].append(task)
        elif task.due_date <= soon_limit:
            groups["soon"].append(task)
        else:
            groups["later"].append(task)
    for key in ("overdue", "soon", "later"):
        groups[key].sort(key=lambda t: (t.due_date, t.id))
    groups["nodate"].sort(key=lambda t: t.id)
    groups["done"].sort(key=lambda t: (t.completed_at or t.created_at), reverse=True)
    return groups
