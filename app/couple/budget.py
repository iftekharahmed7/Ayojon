"""Module 3, feature 4: Budget Optimiser with What-If Scenarios (couples only).

The page shows the budget by category (planned, estimated from the chosen packages, and actually
booked) and a what-if form. Nothing in the real budget changes until a saved scenario is applied.
The rules are in app/services/budget.py. Every route also works without JavaScript.
"""
from flask import abort, flash, redirect, render_template, request, url_for

from ..budget_models import BudgetScenario
from ..extensions import db
from ..services import budget as service
from ..utils import parse_int
from . import bp, current_project


def _my_scenario_or_404(scenario_id):
    scenario = db.session.get(BudgetScenario, scenario_id)
    if scenario is None or scenario.project_id != current_project().id:
        abort(404)      # also hides other couples' scenarios
    return scenario


def _base(project, plan_id):
    """What every answer needs: the categories, the plan and the three numbers per category."""
    categories = service.active_categories()
    plan = service.plan_package(project, plan_id)
    planned = service.planned_by_category(plan)
    estimate = service.estimate_by_category(project, plan)
    actual = service.actual_by_category(project)
    return categories, plan, planned, estimate, actual


def _page(project, plan_id, draft=None, errors=None, loaded=None):
    """Draw the page. `draft` is what is in the what-if form (None = the real budget)."""
    categories, plan, planned, estimate, actual = _base(project, plan_id)
    if draft is None:
        draft = service.draft_from_values("", project.total_budget, planned, categories)
    total, amounts, found = service.parse_draft(draft, categories)
    errors = {**found, **(errors or {})}
    result = service.compare(project, categories, planned, actual, total, amounts) if total is not None and not found else None
    return render_template(
        "couple/budget.html", project=project, categories=categories, plan=plan, plans=service.plans_of(project),
        overview=service.overview(project, categories, planned, estimate, actual),
        draft=draft, errors=errors, result=result, scenarios=service.scenarios_of(project),
        loaded=loaded, max_scenarios=service.MAX_SCENARIOS)


@bp.route("/budget")
def budget():
    project = current_project()
    plan_id = parse_int(request.args.get("plan"))
    scenario_id = parse_int(request.args.get("scenario"))
    if scenario_id is None:
        return _page(project, plan_id)
    scenario = _my_scenario_or_404(scenario_id)
    categories = service.active_categories()
    total, amounts = service.scenario_values(scenario, categories)
    draft = service.draft_from_values(scenario.name, total, amounts, categories)
    return _page(project, plan_id, draft=draft, loaded=scenario)


@bp.route("/budget/preview", methods=["POST"])
def budget_preview():
    """Live comparison: HTMX sends the what-if form after every change and swaps in the answer."""
    project = current_project()
    categories, _plan, planned, _estimate, actual = _base(project, parse_int(request.form.get("plan")))
    draft = service.draft_from_form(request.form, categories)
    total, amounts, errors = service.parse_draft(draft, categories)
    result = service.compare(project, categories, planned, actual, total, amounts) if total is not None and not errors else None
    return render_template("couple/_budget_result.html", result=result, errors=errors, project=project)


@bp.route("/budget/whatif", methods=["POST"])
def budget_whatif():
    """The what-if buttons: reset, reduce the total, move money, save as a scenario. A plain form post."""
    project = current_project()
    plan_id = parse_int(request.form.get("plan"))
    categories, plan, planned, _estimate, _actual = _base(project, plan_id)
    draft = service.draft_from_form(request.form, categories)
    action = request.form.get("action", "preview")

    if action == "reset":
        return redirect(url_for("couple.budget", plan=plan.id if plan else None))
    if action == "reduce":
        draft, problem = service.reduce_total(draft, categories, request.form.get("reduce_percent"),
                                              bool(request.form.get("reduce_scale")))
        if problem:
            flash(problem, "warning")
    elif action == "move":
        draft, problem = service.move_money(draft, categories, parse_int(request.form.get("move_from")),
                                            parse_int(request.form.get("move_to")), request.form.get("move_amount"))
        if problem:
            flash(problem, "warning")
    elif action == "save":
        total, amounts, errors = service.parse_draft(draft, categories)
        if errors:
            flash("Fix the numbers marked in red before saving.", "danger")
        else:
            try:
                scenario = service.save_scenario(project, draft["name"], total, amounts)
            except service.BudgetError as problem:
                flash(problem.message, "warning")
            else:
                flash(f"Scenario '{scenario.name}' saved. Your real budget has not changed.", "success")
                return redirect(url_for("couple.budget", plan=plan.id if plan else None))
    return _page(project, plan_id, draft=draft)


@bp.route("/budget/scenarios/<int:scenario_id>/apply", methods=["POST"])
def budget_scenario_apply(scenario_id):
    project = current_project()
    scenario = _my_scenario_or_404(scenario_id)
    plan = service.plan_package(project, parse_int(request.form.get("plan")))
    try:
        service.apply_scenario(project, scenario, plan)
    except service.BudgetError as problem:
        db.session.rollback()
        flash(problem.message, "warning")
    else:
        flash(f"'{scenario.name}' is now your budget.", "success")
    return redirect(url_for("couple.budget"))


@bp.route("/budget/scenarios/<int:scenario_id>/delete", methods=["POST"])
def budget_scenario_delete(scenario_id):
    scenario = _my_scenario_or_404(scenario_id)
    name = scenario.name
    db.session.delete(scenario)
    db.session.commit()
    flash(f"Scenario '{name}' discarded.", "success")
    return redirect(url_for("couple.budget"))
