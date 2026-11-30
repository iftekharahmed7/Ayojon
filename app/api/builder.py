"""Custom Package Builder (Module 2, feature 2).

A couple picks one real vendor package per category (venue, catering, photography...),
ticks optional add-ons and sets aside a budget per category. The API works out the live
total, compares it with the wedding budget and warns when the budget is exceeded.
The custom package can be saved, edited or deleted before booking.
"""
from decimal import Decimal, InvalidOperation

from flask import g, jsonify, request

from .. import constants as c
from ..extensions import db
from ..models import (AddOn, CategoryBudget, CustomPackage, CustomPackageAddOn, CustomPackageItem,
                      Package, ServiceCategory, User, VendorProfile, utcnow)
from ..utils import clean, format_bdt
from . import NO_JSON, bp, error, project_required, validation_error

MAX_CUSTOM_PACKAGES = 20


# ----- helpers ------------------------------------------------------------
def bookable(vendor):
    """Only approved vendors with an active account can be put in a package."""
    return vendor is not None and vendor.status == c.STATUS_APPROVED and vendor.user.active


def package_cost(package, project):
    """What the package costs this couple. Per-guest prices are multiplied by the guest count."""
    if package.price_per_guest:
        return package.price * project.expected_guest_count
    return package.price


def money(value):
    return float(Decimal(value).quantize(Decimal("0.01")))


def package_option_json(package, project):
    return {
        "package_id": package.id,
        "name": package.name,
        "vendor_id": package.vendor.id,
        "vendor": package.vendor.business_name,
        "price": money(package.price),
        "price_per_guest": package.price_per_guest,
        "cost_for_you": money(package_cost(package, project)),
        "inclusions": [item.text for item in package.inclusions],
    }


def addon_option_json(addon):
    return {"addon_id": addon.id, "name": addon.name, "vendor_id": addon.vendor.id,
            "vendor": addon.vendor.business_name, "price": money(addon.price)}


def summary_json(project, name, packages, addons, budgets, custom_package=None):
    """The package summary: one line per category, the total, and the budget warning."""
    budget_by_category = {category.id: amount for category, amount in budgets}
    lines = []
    total = Decimal("0")
    for package in packages:
        cost = package_cost(package, project)
        vendor_addons = [addon for addon in addons if addon.vendor_id == package.vendor_id]
        addon_total = sum((addon.price for addon in vendor_addons), Decimal("0"))
        category_total = cost + addon_total
        total += category_total
        category_budget = budget_by_category.get(package.vendor.category_id)
        lines.append({
            "category_id": package.vendor.category_id,
            "category": package.vendor.category.name,
            "package": package_option_json(package, project),
            "addons": [addon_option_json(addon) for addon in vendor_addons],
            "category_total": money(category_total),
            "category_budget": money(category_budget) if category_budget is not None else None,
            "over_category_budget": category_budget is not None and category_total > category_budget,
        })
    wedding_budget = project.total_budget
    over_by = total - wedding_budget
    result = {
        "name": name,
        "wedding_budget": money(wedding_budget),
        "lines": lines,
        "category_budgets": [{"category_id": category.id, "category": category.name, "amount": money(amount)}
                             for category, amount in budgets],
        "total": money(total),
        "remaining": money(wedding_budget - total),
        "over_budget": over_by > 0,
        "warning": f"You are {format_bdt(over_by)} over your budget." if over_by > 0 else None,
    }
    if custom_package is not None:
        result = {"id": custom_package.id, **result,
                  "updated_at": custom_package.updated_at.isoformat(timespec="seconds")}
    return result


def saved_summary(custom_package):
    return summary_json(
        g.project, custom_package.name,
        [item.package for item in custom_package.items],
        [row.addon for row in custom_package.addons],
        [(row.category, row.amount) for row in custom_package.budgets],
        custom_package,
    )


def _id_list(value, field, errors):
    """A JSON list of whole numbers, without repeats."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in value):
        errors[field] = "Send a list of ids, for example [1, 4]."
        return []
    return list(dict.fromkeys(value))


def read_builder_body(errors):
    """Check the JSON body. Returns (name, packages, addons, budgets)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None
    name = clean(str(data.get("name") or ""), 120) or "My custom package"

    packages = []
    for package_id in _id_list(data.get("package_ids"), "package_ids", errors):
        package = db.session.get(Package, package_id)
        if package is None or not bookable(package.vendor):
            errors["package_ids"] = f"Package {package_id} does not exist or its vendor is not available."
            break
        packages.append(package)
    if not packages and "package_ids" not in errors:
        errors["package_ids"] = "Choose at least one vendor package."
    categories = [package.vendor.category_id for package in packages]
    if len(categories) != len(set(categories)):
        errors["package_ids"] = "Choose only one package per category."

    addons = []
    chosen_vendors = {package.vendor_id for package in packages}
    for addon_id in _id_list(data.get("addon_ids"), "addon_ids", errors):
        addon = db.session.get(AddOn, addon_id)
        if addon is None or not bookable(addon.vendor):
            errors["addon_ids"] = f"Add-on {addon_id} does not exist."
            break
        if addon.vendor_id not in chosen_vendors:
            errors["addon_ids"] = f"Add-on {addon_id} belongs to {addon.vendor.business_name}: choose one of its packages first."
            break
        addons.append(addon)

    budgets = []
    raw_budgets = data.get("category_budgets") or []
    if not isinstance(raw_budgets, list):
        errors["category_budgets"] = 'Send a list like [{"category_id": 1, "amount": 450000}].'
        raw_budgets = []
    seen = set()
    for row in raw_budgets:
        category = None
        amount = None
        if isinstance(row, dict):
            category_id = row.get("category_id")
            if isinstance(category_id, int) and not isinstance(category_id, bool):
                category = db.session.get(ServiceCategory, category_id)
            try:
                amount = Decimal(str(row.get("amount")))
            except (InvalidOperation, ValueError):
                amount = None
        if category is None or amount is None or not amount.is_finite() or amount <= 0:
            errors["category_budgets"] = "Each budget needs an existing category_id and an amount above 0."
            break
        if category.id in seen:
            errors["category_budgets"] = f"{category.name} has more than one budget."
            break
        seen.add(category.id)
        budgets.append((category, amount.quantize(Decimal("0.01"))))
    return name, packages, addons, budgets


def save_selection(custom_package, name, packages, addons, budgets):
    custom_package.name = name
    custom_package.updated_at = utcnow()
    if custom_package.id is not None:
        # Remove the old choices first, so a category can get its budget again.
        custom_package.items, custom_package.addons, custom_package.budgets = [], [], []
        db.session.flush()
    custom_package.items = [CustomPackageItem(package=package) for package in packages]
    custom_package.addons = [CustomPackageAddOn(addon=addon) for addon in addons]
    custom_package.budgets = [CategoryBudget(category=category, amount=amount) for category, amount in budgets]


def my_custom_package(custom_package_id):
    custom_package = db.session.get(CustomPackage, custom_package_id)
    return custom_package if custom_package is not None and custom_package.project_id == g.project.id else None


# ----- endpoints ------------------------------------------------------------
@bp.route("/builder/options", methods=["GET"])
@project_required
def builder_options():
    """Real vendor packages and add-ons to choose from, grouped by category.
    Optional filter: ?category_id=1"""
    category_id = request.args.get("category_id", type=int)
    query = (Package.query.join(VendorProfile, Package.vendor_id == VendorProfile.id)
             .join(User, VendorProfile.user_id == User.id)
             .filter(VendorProfile.status == c.STATUS_APPROVED, User.active.is_(True)))
    if category_id:
        query = query.filter(VendorProfile.category_id == category_id)
    groups = {}
    for package in query.order_by(VendorProfile.category_id, Package.price).all():
        category = package.vendor.category
        group = groups.setdefault(category.id, {"category_id": category.id, "category": category.name,
                                                "packages": [], "addons": [], "_vendors": set()})
        group["packages"].append(package_option_json(package, g.project))
        if package.vendor_id not in group["_vendors"]:
            group["_vendors"].add(package.vendor_id)
            group["addons"] += [addon_option_json(addon) for addon in package.vendor.addons]
    categories = []
    for group in groups.values():
        group.pop("_vendors")
        categories.append(group)
    return jsonify(wedding_budget=money(g.project.total_budget),
                   guest_count=g.project.expected_guest_count, categories=categories)


@bp.route("/custom-packages/preview", methods=["POST"])
@project_required
def preview_custom_package():
    """Live total: work out the summary and the budget warning without saving anything."""
    errors = {}
    body = read_builder_body(errors)
    if body is None:
        return error(NO_JSON, 400)
    if errors:
        return validation_error(errors)
    return jsonify(summary_json(g.project, *body))


@bp.route("/custom-packages", methods=["POST"])
@project_required
def create_custom_package():
    """Save a custom package."""
    errors = {}
    body = read_builder_body(errors)
    if body is None:
        return error(NO_JSON, 400)
    if errors:
        return validation_error(errors)
    if CustomPackage.query.filter_by(project_id=g.project.id).count() >= MAX_CUSTOM_PACKAGES:
        return error(f"You can keep up to {MAX_CUSTOM_PACKAGES} custom packages. Delete one first.", 400)
    custom_package = CustomPackage(project=g.project)
    save_selection(custom_package, *body)
    db.session.add(custom_package)
    db.session.commit()
    return jsonify(message="Custom package saved.", custom_package=saved_summary(custom_package)), 201


@bp.route("/custom-packages", methods=["GET"])
@project_required
def list_custom_packages():
    """All saved custom packages of the couple, newest first, with their totals."""
    rows = (CustomPackage.query.filter_by(project_id=g.project.id)
            .order_by(CustomPackage.updated_at.desc(), CustomPackage.id.desc()).all())
    result = []
    for custom_package in rows:
        summary = saved_summary(custom_package)
        result.append({key: summary[key] for key in ("id", "name", "total", "over_budget", "updated_at")})
    return jsonify(wedding_budget=money(g.project.total_budget), custom_packages=result)


@bp.route("/custom-packages/<int:custom_package_id>", methods=["GET"])
@project_required
def get_custom_package(custom_package_id):
    """One custom package with its summary per category and the budget warning."""
    custom_package = my_custom_package(custom_package_id)
    if custom_package is None:
        return error("Custom package not found.", 404)
    return jsonify(saved_summary(custom_package))


@bp.route("/custom-packages/<int:custom_package_id>", methods=["PUT"])
@project_required
def update_custom_package(custom_package_id):
    """Edit a custom package: replaces its name, packages, add-ons and category budgets."""
    custom_package = my_custom_package(custom_package_id)
    if custom_package is None:
        return error("Custom package not found.", 404)
    errors = {}
    body = read_builder_body(errors)
    if body is None:
        return error(NO_JSON, 400)
    if errors:
        return validation_error(errors)
    save_selection(custom_package, *body)
    db.session.commit()
    return jsonify(message="Custom package updated.", custom_package=saved_summary(custom_package))


@bp.route("/custom-packages/<int:custom_package_id>", methods=["DELETE"])
@project_required
def delete_custom_package(custom_package_id):
    """Delete a custom package."""
    custom_package = my_custom_package(custom_package_id)
    if custom_package is None:
        return error("Custom package not found.", 404)
    db.session.delete(custom_package)
    db.session.commit()
    return jsonify(message="Custom package deleted.")
