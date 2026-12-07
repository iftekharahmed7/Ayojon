"""Module 2, feature 2: Custom Package Builder (web pages).

The couple picks one vendor package per category, ticks optional services and can set a budget
for each category. The total changes while they choose and is compared with the wedding budget.
Saved packages can be opened, edited and deleted.

The adding up and the saving are done by the functions in app/api/builder.py, so the website and
the API always give the same total.
"""
from decimal import Decimal

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..api.builder import MAX_CUSTOM_PACKAGES, bookable, package_cost, save_selection, summary_json
from ..api.search import visible_vendors
from ..extensions import db
from ..models import CustomPackage, Package, ShortlistItem, VendorProfile
from ..utils import clean, parse_int, parse_money
from . import bp, current_project


# ----- what the couple can choose from --------------------------------------------
def builder_groups(project):
    """Categories with their vendors and packages, ready for the page.

    Vendors saved in My Wedding come first, then vendors in the wedding city, then the cheapest.
    """
    saved = {item.vendor_id for item in ShortlistItem.query.filter_by(user_id=current_user.id)}
    groups = {}
    for vendor in visible_vendors().order_by(VendorProfile.category_id).all():
        if not vendor.packages:
            continue
        group = groups.setdefault(vendor.category_id, {"category": vendor.category, "vendors": []})
        group["vendors"].append({
            "vendor": vendor,
            "saved": vendor.id in saved,
            "free": vendor.is_free_on(project.wedding_date),
            "packages": [(package, package_cost(package, project)) for package in vendor.packages],
        })
    for group in groups.values():
        group["vendors"].sort(key=lambda row: (not row["saved"], row["vendor"].city != project.city,
                                               row["packages"][0][1], row["vendor"].business_name))
    return list(groups.values())


# ----- what the couple chose ---------------------------------------------------------
def empty_choices():
    """packages: {category id: package id}, addons: {addon id}, budgets: {category id: typed text}"""
    return {"name": "", "packages": {}, "addons": set(), "budgets": {}}


def choices_from_form(groups):
    choices = empty_choices()
    choices["name"] = clean(request.form.get("name"), 120)
    choices["addons"] = {parse_int(value) for value in request.form.getlist("addon")} - {None}
    for group in groups:
        category_id = group["category"].id
        package_id = parse_int(request.form.get(f"package_{category_id}"))
        if package_id is not None:
            choices["packages"][category_id] = package_id
        budget = clean(request.form.get(f"budget_{category_id}"), 20)
        if budget:
            choices["budgets"][category_id] = budget
    return choices


def choices_from_saved(custom_package):
    choices = empty_choices()
    choices["name"] = custom_package.name
    choices["packages"] = {item.package.vendor.category_id: item.package_id for item in custom_package.items
                           if bookable(item.package.vendor)}
    choices["addons"] = {row.addon_id for row in custom_package.addons}
    choices["budgets"] = {row.category_id: f"{row.amount:.0f}" for row in custom_package.budgets}
    return choices


def check_choices(choices, groups, errors):
    """Turn the choices into database rows. Returns (packages, addons, budgets).

    Only real packages of approved vendors are accepted. Optional services count only when
    a package of the same vendor is chosen.
    """
    packages, addons, budgets = [], [], []
    for group in groups:
        category = group["category"]
        chosen = choices["packages"].get(category.id)
        for row in group["vendors"]:
            for package, _cost in row["packages"]:
                if package.id == chosen:
                    packages.append(package)
                    addons += [addon for addon in row["vendor"].addons if addon.id in choices["addons"]]
        typed = choices["budgets"].get(category.id)
        if typed:
            amount = parse_money(typed)
            if amount is None:
                errors[f"budget_{category.id}"] = "Use a number in taka, for example 100000."
            else:
                budgets.append((category, amount))
    return packages, addons, budgets


def build_summary(project, name, packages, addons, budgets):
    """The total and the warnings, for the summary box."""
    summary = summary_json(project, name, packages, addons, budgets)
    total, wedding_budget = Decimal(str(summary["total"])), project.total_budget
    summary["percent"] = min(int(total * 100 / wedding_budget), 100) if wedding_budget else 100
    summary["planned"] = sum((amount for _category, amount in budgets), Decimal("0"))
    summary["planned_too_much"] = summary["planned"] > wedding_budget
    summary["booked"] = [package.vendor.business_name for package in packages
                         if not package.vendor.is_free_on(project.wedding_date)]
    return summary


def saved_package_summary(custom_package):
    """(summary, names of chosen packages whose vendor has left the site)."""
    chosen = [item.package for item in custom_package.items]
    packages = [package for package in chosen if bookable(package.vendor)]
    gone = [f"{package.name} ({package.vendor.business_name})" for package in chosen if not bookable(package.vendor)]
    summary = build_summary(custom_package.project, custom_package.name, packages,
                            [row.addon for row in custom_package.addons],
                            [(row.category, row.amount) for row in custom_package.budgets])
    return summary, gone


def _my_custom_package_or_404(custom_package_id):
    custom_package = db.session.get(CustomPackage, custom_package_id)
    if custom_package is None or custom_package.project_id != current_project().id:
        abort(404)      # also hides other couples' packages
    return custom_package


# ----- pages --------------------------------------------------------------------------
@bp.route("/builder")
def builder():
    """The saved custom packages."""
    rows = (CustomPackage.query.filter_by(project_id=current_project().id)
            .order_by(CustomPackage.updated_at.desc(), CustomPackage.id.desc()).all())
    return render_template("couple/builder.html", project=current_project(),
                           saved=[(row, *saved_package_summary(row)) for row in rows],
                           limit=MAX_CUSTOM_PACKAGES)


def _builder_form(custom_package):
    """The page where the couple chooses. Used for a new package and for editing one."""
    project = current_project()
    groups = builder_groups(project)
    errors = {}
    if request.method == "POST":
        choices = choices_from_form(groups)
        packages, addons, budgets = check_choices(choices, groups, errors)
        if not packages:
            errors["packages"] = "Choose at least one package."
        if not errors:
            is_new = custom_package is None
            if is_new:
                custom_package = CustomPackage(project=project)
            save_selection(custom_package, choices["name"] or "My custom package", packages, addons, budgets)
            db.session.add(custom_package)
            db.session.commit()
            flash(f"'{custom_package.name}' {'saved' if is_new else 'updated'}.", "success")
            return redirect(url_for("couple.builder_view", custom_package_id=custom_package.id))
    else:
        choices = choices_from_saved(custom_package) if custom_package is not None else _first_choices()
        packages, addons, budgets = check_choices(choices, groups, errors)
    return render_template(
        "couple/builder_form.html", project=project, groups=groups, choices=choices, errors=errors,
        custom_package=custom_package, summary=build_summary(project, choices["name"], packages, addons, budgets),
    )


def _first_choices():
    """A new package is empty, or starts with the package in ?package=3 ("Use in my package")."""
    choices = empty_choices()
    package_id = parse_int(request.args.get("package"))
    package = db.session.get(Package, package_id) if package_id is not None else None
    if package is not None and bookable(package.vendor):
        choices["packages"][package.vendor.category_id] = package.id
    return choices


@bp.route("/builder/new", methods=["GET", "POST"])
def builder_new():
    if CustomPackage.query.filter_by(project_id=current_project().id).count() >= MAX_CUSTOM_PACKAGES:
        flash(f"You can keep up to {MAX_CUSTOM_PACKAGES} custom packages. Delete one first.", "warning")
        return redirect(url_for("couple.builder"))
    return _builder_form(None)


@bp.route("/builder/preview", methods=["POST"])
def builder_preview():
    """Live total: HTMX sends the form after every change and puts the answer in the summary box."""
    project = current_project()
    groups = builder_groups(project)
    errors = {}
    choices = choices_from_form(groups)
    summary = build_summary(project, choices["name"], *check_choices(choices, groups, errors))
    return render_template("couple/_builder_summary.html", summary=summary, errors=errors)


@bp.route("/builder/<int:custom_package_id>")
def builder_view(custom_package_id):
    custom_package = _my_custom_package_or_404(custom_package_id)
    summary, gone = saved_package_summary(custom_package)
    return render_template("couple/builder_view.html", project=current_project(),
                           custom_package=custom_package, summary=summary, gone=gone, errors={})


@bp.route("/builder/<int:custom_package_id>/edit", methods=["GET", "POST"])
def builder_edit(custom_package_id):
    return _builder_form(_my_custom_package_or_404(custom_package_id))


@bp.route("/builder/<int:custom_package_id>/delete", methods=["POST"])
def builder_delete(custom_package_id):
    custom_package = _my_custom_package_or_404(custom_package_id)
    name = custom_package.name
    db.session.delete(custom_package)
    db.session.commit()
    flash(f"'{name}' deleted.", "success")
    return redirect(url_for("couple.builder"))
