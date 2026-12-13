"""The rules for the Budget Optimiser (Module 3, feature 4).

Three numbers per category:
  planned   the amount the couple set aside (the category budgets of their "plan", a saved custom package)
  estimate  what the vendor packages chosen in that plan add up to
  actual    money committed to real bookings: the estimated cost of accepted and completed booking requests

actual_by_category() is the ONE place that decides what "actual spending" means. When payments
(Module 3, member 3) exist, add the paid deposits there and the whole page follows.

A what-if scenario is a hypothetical total plus an amount per category. It changes nothing until it
is applied. The page code is in app/couple/budget.py.
"""
from decimal import Decimal, InvalidOperation

from ..api.builder import MAX_CUSTOM_PACKAGES, bookable, summary_json
from ..booking_models import HOLDS_DATE, BookingRequest
from ..budget_models import APPLIED, BudgetScenario, BudgetScenarioItem
from ..extensions import db
from ..models import CategoryBudget, CustomPackage, ServiceCategory, VendorProfile, utcnow
from ..utils import format_bdt

ZERO = Decimal("0")
MAX_AMOUNT = Decimal("1000000000")      # 100 crore, the same limit as the wedding budget
MAX_SCENARIOS = 10
PLAN_NAME = "Budget plan"


class BudgetError(Exception):
    """A rule was broken. `message` is safe to show to the user."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


# ----- reading the real budget -----------------------------------------------------------------
def active_categories():
    return ServiceCategory.query.filter_by(active=True).order_by(ServiceCategory.name).all()


def plans_of(project):
    return (CustomPackage.query.filter_by(project_id=project.id)
            .order_by(CustomPackage.updated_at.desc(), CustomPackage.id.desc()).all())


def plan_package(project, plan_id=None):
    """The saved custom package whose category budgets are "the plan".

    The one asked for (plan_id) if it is this couple's, else the most recently changed package that
    has category budgets, else None."""
    plans = plans_of(project)
    for plan in plans:
        if plan.id == plan_id:
            return plan
    for plan in plans:
        if plan.budgets:
            return plan
    return None


def planned_by_category(plan):
    return {row.category_id: row.amount for row in plan.budgets} if plan is not None else {}


def estimate_by_category(project, plan):
    """What the packages chosen in the plan cost, per category (the builder's own adding up)."""
    if plan is None:
        return {}
    packages = [item.package for item in plan.items if bookable(item.package.vendor)]
    summary = summary_json(project, plan.name, packages, [row.addon for row in plan.addons], [])
    return {line["category_id"]: Decimal(str(line["category_total"])) for line in summary["lines"]}


def actual_by_category(project):
    """Money committed to bookings the vendor accepted (or completed), per category."""
    rows = (db.session.query(VendorProfile.category_id, BookingRequest.estimated_cost)
            .select_from(BookingRequest)
            .join(VendorProfile, BookingRequest.vendor_id == VendorProfile.id)
            .filter(BookingRequest.project_id == project.id, BookingRequest.status.in_(HOLDS_DATE)))
    totals = {}
    for category_id, cost in rows:
        totals[category_id] = totals.get(category_id, ZERO) + (cost or ZERO)
    return totals


def overview(project, categories, planned, estimate, actual):
    """One row per category for the table, and the totals."""
    rows = []
    for category in categories:
        plan_amount = planned.get(category.id, ZERO)
        spent = actual.get(category.id, ZERO)
        if plan_amount > 0:
            percent = min(int(spent * 100 / plan_amount), 100)
        else:
            percent = 100 if spent > 0 else 0
        rows.append({"category": category, "planned": plan_amount, "estimate": estimate.get(category.id, ZERO),
                     "actual": spent, "left": plan_amount - spent, "over": spent > plan_amount, "percent": percent})
    total_planned = sum(planned.values(), ZERO)
    total_actual = sum(actual.values(), ZERO)
    return {"rows": rows, "planned": total_planned, "actual": total_actual,
            "estimate": sum(estimate.values(), ZERO),
            "unplanned": project.total_budget - total_planned,
            "left_of_total": project.total_budget - total_actual}


# ----- the draft (what is typed into the what-if form) ------------------------------------------------
def amount_text(amount):
    """Decimal -> text for an input box. Zero is shown empty."""
    if amount is None or amount == 0:
        return ""
    return f"{amount:.0f}" if amount == amount.to_integral_value() else f"{amount:.2f}"


def parse_amount(text):
    """Taka typed by the couple: empty = 0. None when it is not a usable number."""
    text = (text or "").replace(",", "").replace("৳", "").strip()
    if not text:
        return ZERO
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or amount > MAX_AMOUNT:
        return None
    return amount.quantize(Decimal("0.01"))


def draft_from_values(name, total, amounts, categories):
    """A form-like dict of texts: name, total_budget and amount_<category id>."""
    draft = {"name": name, "total_budget": amount_text(total)}
    for category in categories:
        draft[f"amount_{category.id}"] = amount_text(amounts.get(category.id, ZERO))
    return draft


def draft_from_form(form, categories):
    draft = {"name": " ".join((form.get("name") or "").split())[:120],
             "total_budget": (form.get("total_budget") or "").strip()[:20]}
    for category in categories:
        draft[f"amount_{category.id}"] = (form.get(f"amount_{category.id}") or "").strip()[:20]
    return draft


def parse_draft(draft, categories):
    """(total, {category id: amount}, errors). `total` is None when it is empty or wrong."""
    errors = {}
    total = parse_amount(draft.get("total_budget"))
    if total is None or total <= 0:
        errors["total_budget"] = "Enter the total budget in taka, for example 800000."
        total = None
    amounts = {}
    for category in categories:
        key = f"amount_{category.id}"
        amount = parse_amount(draft.get(key))
        if amount is None:
            errors[key] = "Use a number in taka, for example 100000."
        else:
            amounts[category.id] = amount
    return total, amounts, errors


def reduce_total(draft, categories, percent_text, scale_categories):
    """Take a percent off the total (and, if asked, off every category). Returns (draft, problem)."""
    total, amounts, errors = parse_draft(draft, categories)
    percent = parse_amount(percent_text)
    if total is None or errors:
        return draft, "Fix the numbers marked in red first."
    if percent is None or not 0 < percent <= 90:
        return draft, "Enter a percent from 1 to 90."
    factor = (Decimal(100) - percent) / Decimal(100)
    new_amounts = {key: (value * factor).quantize(Decimal("0.01")) if scale_categories else value
                   for key, value in amounts.items()}
    return draft_from_values(draft["name"], (total * factor).quantize(Decimal("0.01")), new_amounts, categories), None


def move_money(draft, categories, from_id, to_id, amount_text_value):
    """Move an amount from one category to another. Returns (draft, problem)."""
    total, amounts, errors = parse_draft(draft, categories)
    if errors and set(errors) - {"total_budget"}:
        return draft, "Fix the numbers marked in red first."
    amount = parse_amount(amount_text_value)
    if from_id not in amounts or to_id not in amounts or from_id == to_id:
        return draft, "Choose two different categories."
    if amount is None or amount <= 0:
        return draft, "Enter the amount to move, for example 50000."
    if amounts[from_id] < amount:
        return draft, f"That category only has {format_bdt(amounts[from_id])} to move."
    amounts[from_id] -= amount
    amounts[to_id] += amount
    return draft_from_values(draft["name"], total if total is not None else ZERO, amounts, categories), None


def compare(project, categories, planned, actual, total, amounts):
    """The draft next to the real budget, with warnings."""
    rows = []
    warnings = []
    for category in categories:
        current = planned.get(category.id, ZERO)
        draft_amount = amounts.get(category.id, ZERO)
        booked = actual.get(category.id, ZERO)
        rows.append({"category": category, "current": current, "draft": draft_amount,
                     "delta": draft_amount - current, "actual": booked, "below_actual": draft_amount < booked})
        if draft_amount < booked:
            warnings.append(f"{category.name} is set below the {format_bdt(booked)} you have already booked.")
    allocated_current = sum(planned.values(), ZERO)
    allocated_draft = sum(amounts.values(), ZERO)
    booked_total = sum(actual.values(), ZERO)
    if allocated_draft > total:
        warnings.insert(0, f"Your categories add up to {format_bdt(allocated_draft)}, "
                           f"which is {format_bdt(allocated_draft - total)} more than the total.")
    if total < booked_total:
        warnings.insert(0, f"The total is below the {format_bdt(booked_total)} you have already booked.")
    return {
        "current_total": project.total_budget, "draft_total": total, "total_delta": total - project.total_budget,
        "allocated_current": allocated_current, "allocated_draft": allocated_draft,
        "free_current": project.total_budget - allocated_current, "free_draft": total - allocated_draft,
        "rows": rows, "warnings": warnings, "fits": allocated_draft <= total,
    }


# ----- scenarios ----------------------------------------------------------------------------------------
def scenarios_of(project):
    return (BudgetScenario.query.filter_by(project_id=project.id)
            .order_by(BudgetScenario.created_at.desc(), BudgetScenario.id.desc()).all())


def save_scenario(project, name, total, amounts):
    if not name:
        raise BudgetError("Give the scenario a name so you can find it later.")
    if BudgetScenario.query.filter_by(project_id=project.id).count() >= MAX_SCENARIOS:
        raise BudgetError(f"You can keep up to {MAX_SCENARIOS} scenarios. Discard one first.")
    scenario = BudgetScenario(project=project, name=name, total_budget=total)
    scenario.items = [BudgetScenarioItem(category_id=category_id, amount=amount)
                      for category_id, amount in amounts.items() if amount > 0]
    db.session.add(scenario)
    db.session.commit()
    return scenario


def scenario_values(scenario, categories):
    """(total, {category id: amount}) of a saved scenario. Categories that were removed are skipped."""
    known = {category.id for category in categories}
    return scenario.total_budget, {item.category_id: item.amount for item in scenario.items
                                   if item.category_id in known}


def apply_scenario(project, scenario, plan):
    """Make the scenario the real budget: the wedding total and the plan's category budgets."""
    allocated = scenario.allocated
    if allocated > scenario.total_budget:
        raise BudgetError(f"The categories add up to {format_bdt(allocated)}, which is more than the "
                          f"{format_bdt(scenario.total_budget)} total. Change the scenario first.")
    if plan is None:
        if CustomPackage.query.filter_by(project_id=project.id).count() >= MAX_CUSTOM_PACKAGES:
            raise BudgetError("You have too many custom packages to add a budget plan. Delete one in the Builder.")
        plan = CustomPackage(project=project, name=PLAN_NAME)
        db.session.add(plan)
        db.session.flush()
    project.total_budget = scenario.total_budget
    # Remove the old category budgets first, so a category can get its new amount (a unique pair).
    plan.budgets = []
    db.session.flush()
    plan.budgets = [CategoryBudget(category_id=item.category_id, amount=item.amount)
                    for item in scenario.items if item.amount > 0]
    plan.updated_at = utcnow()
    scenario.status = APPLIED
    scenario.applied_at = utcnow()
    db.session.commit()
    return plan
