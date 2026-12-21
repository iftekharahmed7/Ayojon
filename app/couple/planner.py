"""Module 4: the AI planner page (vendor matching from real listings).

/couple/planner        choose categories and write wishes; see the plan (POST makes the plan)
/couple/planner/save   save the plan as a custom package (Module 2.2), ready for the budget and bookings
The rules are in app/services/ai_planner.py.
"""
import time

from flask import flash, redirect, render_template, request, session, url_for

from ..api.builder import MAX_CUSTOM_PACKAGES, bookable, save_selection
from ..extensions import db
from ..models import CustomPackage, Package
from ..services import ai_chat, ai_planner
from ..services.budget import plan_package
from ..utils import clean_multiline, format_date, today_bd
from . import bp, current_project

HOURLY_LIMIT = 10           # AI plans per couple per hour
LIMIT_KEY = "ai_plans_made"


def _allowed():
    now = time.time()
    recent = [stamp for stamp in session.get(LIMIT_KEY, []) if now - stamp < 3600]
    session[LIMIT_KEY] = recent
    return len(recent) < HOURLY_LIMIT


def _note_use():
    session[LIMIT_KEY] = session.get(LIMIT_KEY, []) + [time.time()]


@bp.route("/planner", methods=["GET", "POST"])
def planner():
    project = current_project()
    categories = ai_planner.active_categories()
    chosen_ids = {category.id for category in categories}
    wishes, plan = "", None
    if request.method == "POST":
        picked = {int(value) for value in request.form.getlist("category") if value.isdigit()}
        chosen_ids = picked & chosen_ids
        wishes = clean_multiline(request.form.get("wishes"), ai_planner.MAX_WISHES)
        if not chosen_ids:
            flash("Choose at least one kind of vendor.", "danger")
        else:
            use_ai = _allowed()
            if not use_ai:
                flash(f"You can ask the AI for {HOURLY_LIMIT} plans an hour. This plan was made by simple rules.", "warning")
            elif ai_chat.is_configured():
                _note_use()
            plan = ai_planner.make_plan(project, [c for c in categories if c.id in chosen_ids], wishes,
                                        custom_plan=plan_package(project), use_ai=use_ai)
    return render_template("couple/planner.html", project=project, categories=categories, chosen_ids=chosen_ids,
                           wishes=wishes, plan=plan, ai_ready=ai_chat.is_configured(),
                           max_wishes=ai_planner.MAX_WISHES)


@bp.route("/planner/save", methods=["POST"])
def planner_save():
    project = current_project()
    if CustomPackage.query.filter_by(project_id=project.id).count() >= MAX_CUSTOM_PACKAGES:
        flash(f"You can keep up to {MAX_CUSTOM_PACKAGES} custom packages. Delete one first.", "danger")
        return redirect(url_for("couple.builder"))
    packages, seen = [], set()
    for value in request.form.getlist("package_id"):
        package = db.session.get(Package, int(value)) if value.isdigit() else None
        if package is None or not bookable(package.vendor) or package.vendor.category_id in seen:
            flash("A vendor in this plan is no longer available. Please make the plan again.", "danger")
            return redirect(url_for("couple.planner"))
        seen.add(package.vendor.category_id)
        packages.append(package)
    if not packages:
        return redirect(url_for("couple.planner"))
    targets = ai_planner.budget_targets(project, ai_planner.active_categories(), plan_package(project))
    budgets = [(package.vendor.category, targets[package.vendor.category_id]) for package in packages
               if package.vendor.category_id in targets]
    custom = CustomPackage(project=project, name=f"AI plan {format_date(today_bd())}"[:120])
    db.session.add(custom)
    save_selection(custom, custom.name, packages, [], budgets)
    db.session.commit()
    flash("Plan saved as a custom package. You can change it, compare it and request bookings from here.", "success")
    return redirect(url_for("couple.builder_view", custom_package_id=custom.id))
