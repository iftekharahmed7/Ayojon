
from decimal import Decimal, InvalidOperation

from flask import flash, redirect, render_template, request, url_for

from .. import constants as c
from ..extensions import db
from ..models import Package, ServiceCategory, User, VendorProfile
from . import bp


def _available_packages(category_id=None, min_price=None, max_price=None,
                        sort_order="low"):
    """Return packages from active categories and approved, active vendors."""

    query = (
        Package.query
        .join(VendorProfile, Package.vendor_id == VendorProfile.id)
        .join(User, VendorProfile.user_id == User.id)
        .join(
            ServiceCategory,
            VendorProfile.category_id == ServiceCategory.id,
        )
        .filter(
            VendorProfile.status == c.STATUS_APPROVED,
            User.active.is_(True),
            ServiceCategory.active.is_(True),
        )
    )

    if category_id is not None:
        query = query.filter(VendorProfile.category_id == category_id)

    if min_price is not None:
        query = query.filter(Package.price >= min_price)

    if max_price is not None:
        query = query.filter(Package.price <= max_price)

    if sort_order == "high":
        query = query.order_by(Package.price.desc())
    else:
        query = query.order_by(Package.price.asc())

    return query.all()


def _read_price_filter(field_name):
    """Read and validate a minimum or maximum price from the URL."""

    raw_value = request.args.get(field_name, "").strip()

    if not raw_value:
        return None

    try:
        value = Decimal(raw_value)
    except InvalidOperation:
        flash("Please enter a valid price.", "warning")
        return None

    if not value.is_finite() or value < 0:
        flash("Price must be a valid non-negative number.", "warning")
        return None

    return value


@bp.route("/package-comparison", methods=["GET", "POST"])
def package_comparison():
    """Filter packages by category and price, then compare up to three."""

    if request.method == "POST":
        selected_ids = request.form.getlist("package_ids")

        if len(selected_ids) < 2 or len(selected_ids) > 3:
            flash("Please select between 2 and 3 packages.", "warning")
            return redirect(url_for("couple.package_comparison"))

        try:
            package_ids = [int(value) for value in selected_ids]
        except (TypeError, ValueError):
            flash("Invalid package selection.", "danger")
            return redirect(url_for("couple.package_comparison"))

        if len(set(package_ids)) != len(package_ids):
            flash("You cannot select the same package twice.", "warning")
            return redirect(url_for("couple.package_comparison"))

        available = _available_packages()
        package_lookup = {
            package.id: package for package in available
        }

        if any(package_id not in package_lookup for package_id in package_ids):
            flash("One or more selected packages are unavailable.", "warning")
            return redirect(url_for("couple.package_comparison"))

        selected_packages = [
            package_lookup[package_id] for package_id in package_ids
        ]

        # All packages must belong to the same service category.
        category_ids = {
            package.vendor.category_id for package in selected_packages
        }

        if len(category_ids) != 1:
            flash(
                "You can only compare packages from the same service category.",
                "warning",
            )
            return redirect(url_for("couple.package_comparison"))

        # Do not compare fixed prices against per-guest prices.
        pricing_types = {
            package.price_per_guest for package in selected_packages
        }

        if len(pricing_types) != 1:
            flash(
                "Please select packages with the same pricing basis "
                "(fixed price or per guest).",
                "warning",
            )
            return redirect(url_for("couple.package_comparison"))

        return render_template(
            "couple/package_comparison_result.html",
            packages=selected_packages,
        )

    categories = (
        ServiceCategory.query
        .filter_by(active=True)
        .order_by(ServiceCategory.name)
        .all()
    )

    category_id = request.args.get("category_id", type=int)
    min_price = _read_price_filter("min_price")
    max_price = _read_price_filter("max_price")
    sort_order = request.args.get("sort", "low")

    if sort_order not in ("low", "high"):
        sort_order = "low"

    selected_category = None

    if category_id is not None:
        selected_category = next(
            (item for item in categories if item.id == category_id),
            None,
        )

        if selected_category is None:
            flash("Please choose a valid service category.", "warning")
            category_id = None

    if (
        min_price is not None
        and max_price is not None
        and min_price > max_price
    ):
        flash("Minimum price cannot exceed maximum price.", "warning")
        min_price = None
        max_price = None

    packages = []

    # Do not show unrelated packages before a category is selected.
    if selected_category is not None:
        packages = _available_packages(
            category_id=category_id,
            min_price=min_price,
            max_price=max_price,
            sort_order=sort_order,
        )

    return render_template(
        "couple/package_comparison.html",
        packages=packages,
        categories=categories,
        selected_category=selected_category,
        category_id=category_id,
        min_price=min_price,
        max_price=max_price,
        sort_order=sort_order,
    )
