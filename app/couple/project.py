"""Module 1, feature 2: wedding project setup (and the couple's dashboard)."""
from decimal import Decimal

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import constants as c
from ..extensions import db
from ..models import Ceremony, ChecklistTask, WeddingProject
from ..services.checklist import build_checklist, checklist_progress, reschedule_checklist
from ..utils import clean, log_activity, parse_date, parse_int, parse_money, today_bd
from . import bp, current_project

MAX_EXPECTED_GUESTS = 10000
MAX_BUDGET = Decimal("1000000000")  # 100 crore


def read_project_form(errors, existing=None, form=None, owner_name=None):
    """`form` is the submitted values: the web form by default, or the JSON body from the API."""
    form = request.form if form is None else form
    owner_name = owner_name or current_user.name
    title = clean(form.get("title"), 150)
    wedding_date = parse_date(form.get("wedding_date"))
    city = form.get("city", "")
    expected = parse_int(form.get("expected_guest_count"), minimum=1, maximum=MAX_EXPECTED_GUESTS)
    budget = parse_money(form.get("total_budget"), maximum=MAX_BUDGET)
    tradition = form.get("tradition", "")

    if wedding_date is None:
        errors["wedding_date"] = "Choose the wedding date."
    elif wedding_date < today_bd() and (existing is None or wedding_date != existing.wedding_date):
        errors["wedding_date"] = "The wedding date cannot be in the past."
    if city not in c.CITIES:
        errors["city"] = "Choose the city."
    if expected is None:
        errors["expected_guest_count"] = f"Enter a number of guests from 1 to {MAX_EXPECTED_GUESTS}."
    if budget is None:
        errors["total_budget"] = "Enter the total budget in taka, for example 800000."
    if tradition not in c.TRADITION_LABELS:
        errors["tradition"] = "Choose a tradition."

    return {
        "title": title or f"{owner_name}'s wedding",
        "wedding_date": wedding_date,
        "city": city,
        "expected_guest_count": expected,
        "total_budget": budget,
        "tradition": tradition,
    }


@bp.route("/project/new", methods=["GET", "POST"])
def project_new():
    if current_project() is not None:
        return redirect(url_for("couple.project_edit"))

    errors, form = {}, {}
    if request.method == "POST":
        data = read_project_form(errors)
        form = dict(request.form)
        if not errors:
            project = WeddingProject(owner=current_user, **data)
            db.session.add(project)
            task_count = build_checklist(project)
            log_activity("project.created", f"{project.title} ({project.city}, {project.wedding_date})")
            db.session.commit()
            flash(f"Wedding project created. We added {task_count} checklist tasks "
                  "counted back from your wedding date.", "success")
            return redirect(url_for("couple.dashboard"))

    return render_template("couple/project_form.html", project=None, form=form, errors=errors)


@bp.route("/project/edit", methods=["GET", "POST"])
def project_edit():
    project = current_project()
    errors = {}
    if request.method == "POST":
        data = read_project_form(errors, existing=project)
        form = dict(request.form)
        if not errors:
            old_date = project.wedding_date
            for key, value in data.items():
                setattr(project, key, value)
            if project.wedding_date != old_date:
                # Keep the plan in step with the new date.
                shift = project.wedding_date - old_date
                moved = reschedule_checklist(project)
                for ceremony in project.ceremonies:
                    ceremony.date = ceremony.date + shift
                flash(f"Wedding date changed: {moved} open checklist deadlines and "
                      f"{len(project.ceremonies)} functions on your timeline were moved to match.", "info")
            db.session.commit()
            flash("Wedding project updated.", "success")
            return redirect(url_for("couple.dashboard"))
    else:
        form = {
            "title": project.title,
            "wedding_date": project.wedding_date.isoformat(),
            "city": project.city,
            "expected_guest_count": str(project.expected_guest_count),
            "total_budget": f"{project.total_budget:.0f}",
            "tradition": project.tradition,
        }
    return render_template("couple/project_form.html", project=project, form=form, errors=errors)


@bp.route("/")
def dashboard():
    project = current_project()
    today = today_bd()
    tasks = ChecklistTask.query.filter_by(project_id=project.id).all()
    done, total, percent = checklist_progress(tasks)
    open_tasks = sorted(
        (t for t in tasks if not t.is_done and t.due_date is not None),
        key=lambda t: (t.due_date, t.id),
    )[:5]
    overdue_count = sum(1 for t in tasks if not t.is_done and t.due_date and t.due_date < today)
    ceremonies = (
        Ceremony.query.filter_by(project_id=project.id)
        .order_by(Ceremony.date, Ceremony.time.is_(None), Ceremony.time, Ceremony.id).all()
    )
    return render_template(
        "couple/dashboard.html", project=project, days_left=(project.wedding_date - today).days,
        done=done, total=total, percent=percent, open_tasks=open_tasks,
        overdue_count=overdue_count, ceremonies=ceremonies,
    )
