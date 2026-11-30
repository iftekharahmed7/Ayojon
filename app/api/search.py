"""Vendor Search & Discovery with Maps (Module 2, feature 1).

Anyone can search approved vendors by category, city, price range and wedding date,
see them on a map and open a vendor's full profile. A logged-in couple can add
vendors to "My Wedding" (a shortlist).
"""
from decimal import Decimal, InvalidOperation

from flask import g, jsonify, request, url_for
from sqlalchemy import func

from .. import constants as c
from ..extensions import db
from ..models import Package, ServiceCategory, ShortlistItem, User, VendorProfile
from ..utils import parse_date, today_bd
from . import NO_JSON, bp, error, token_required, validation_error

MAX_PER_PAGE = 50


# ----- helpers ------------------------------------------------------------
def visible_vendors():
    """Approved vendors with an active account."""
    return (VendorProfile.query.join(User, VendorProfile.user_id == User.id)
            .filter(VendorProfile.status == c.STATUS_APPROVED, User.active.is_(True)))


def _price(name, errors):
    raw = request.args.get(name, "").replace(",", "").strip()
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        value = None
    if value is None or not value.is_finite() or value < 0:
        errors[name] = "Use a number in taka, for example 20000."
        return None
    return value


def read_filters():
    """Search filters from the URL. Returns (filters, errors)."""
    errors = {}
    filters = {
        "category_id": request.args.get("category_id", type=int),
        "city": request.args.get("city", "").strip() or None,
        "min_price": _price("min_price", errors),
        "max_price": _price("max_price", errors),
        "date": None,
        "available_only": request.args.get("available_only", "").lower() in ("1", "true", "yes"),
    }
    raw_date = request.args.get("date", "").strip()
    if raw_date:
        filters["date"] = parse_date(raw_date)
        if filters["date"] is None:
            errors["date"] = "Use the format YYYY-MM-DD."
    if filters["city"] and filters["city"] not in c.CITIES:
        errors["city"] = "Choose one of the cities from GET /api/vendors/filters."
    if filters["available_only"] and not raw_date:
        errors["available_only"] = "Give a date to search only vendors free on that date."
    if (filters["min_price"] is not None and filters["max_price"] is not None
            and filters["min_price"] > filters["max_price"]):
        errors["max_price"] = "max_price must be at least min_price."
    return filters, errors


def search_vendors(filters):
    """Vendors that match the filters, by name."""
    query = visible_vendors()
    if filters["category_id"]:
        query = query.filter(VendorProfile.category_id == filters["category_id"])
    if filters["city"]:
        query = query.filter(VendorProfile.city == filters["city"])
    if filters["min_price"] is not None or filters["max_price"] is not None:
        # The vendor's starting price (cheapest package) must be inside the range.
        cheapest = (db.session.query(Package.vendor_id, func.min(Package.price).label("start"))
                    .group_by(Package.vendor_id).subquery())
        query = query.join(cheapest, cheapest.c.vendor_id == VendorProfile.id)
        if filters["min_price"] is not None:
            query = query.filter(cheapest.c.start >= filters["min_price"])
        if filters["max_price"] is not None:
            query = query.filter(cheapest.c.start <= filters["max_price"])
    vendors = query.order_by(VendorProfile.business_name).all()
    if filters["available_only"]:
        vendors = [vendor for vendor in vendors if vendor.is_free_on(filters["date"])]
    return vendors


def photo_url(photo):
    return url_for("main.uploaded_file", filename=photo.filename, _external=True)


def vendor_card_json(vendor, day):
    start = vendor.starting_price
    return {
        "id": vendor.id,
        "business_name": vendor.business_name,
        "category": vendor.category.name,
        "city": vendor.city,
        "starting_price": float(start) if start is not None else None,
        "photo": photo_url(vendor.photos[0]) if vendor.photos else None,
        "available_on_date": vendor.is_free_on(day) if day else None,
        "on_map": vendor.latitude is not None and vendor.longitude is not None,
    }


def vendor_detail_json(vendor, day):
    upcoming = [booked.date.isoformat() for booked in vendor.booked_dates if booked.date >= today_bd()]
    return {
        **vendor_card_json(vendor, day),
        "description": vendor.description,
        "contact_phone": vendor.contact_phone,
        "contact_email": vendor.contact_email,
        "latitude": vendor.latitude,
        "longitude": vendor.longitude,
        "packages": [{"id": p.id, "name": p.name, "price": float(p.price), "price_per_guest": p.price_per_guest,
                      "inclusions": [i.text for i in p.inclusions]} for p in vendor.packages],
        "addons": [{"id": a.id, "name": a.name, "price": float(a.price)} for a in vendor.addons],
        "portfolio": [photo_url(photo) for photo in vendor.photos],
        "booked_dates": upcoming,
    }


def visible_vendor(vendor_id):
    vendor = db.session.get(VendorProfile, vendor_id)
    if vendor is None or vendor.status != c.STATUS_APPROVED or not vendor.user.active:
        return None
    return vendor


# ----- search and map (no login needed) ---------------------------------------
@bp.route("/vendors/filters", methods=["GET"])
def search_filters():
    """Values for the search filters: categories, cities and the price range on offer."""
    categories = ServiceCategory.query.filter_by(active=True).order_by(ServiceCategory.name).all()
    low, high = (db.session.query(func.min(Package.price), func.max(Package.price))
                 .join(VendorProfile, Package.vendor_id == VendorProfile.id)
                 .filter(VendorProfile.status == c.STATUS_APPROVED).one())
    return jsonify(
        categories=[{"id": category.id, "name": category.name} for category in categories],
        cities=c.CITIES,
        price_range={"min": float(low) if low is not None else None, "max": float(high) if high is not None else None},
    )


@bp.route("/vendors/search", methods=["GET"])
def vendor_search():
    """Search approved vendors. Filters (all optional): category_id, city, min_price,
    max_price, date (YYYY-MM-DD), available_only=true, page, per_page."""
    filters, errors = read_filters()
    if errors:
        return validation_error(errors)
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 10, type=int), 1), MAX_PER_PAGE)
    vendors = search_vendors(filters)
    total = len(vendors)
    pages = max((total + per_page - 1) // per_page, 1)
    shown = vendors[(page - 1) * per_page: page * per_page]
    return jsonify(
        total=total, page=page, pages=pages, per_page=per_page,
        results=[vendor_card_json(vendor, filters["date"]) for vendor in shown],
    )


@bp.route("/vendors/map", methods=["GET"])
def vendor_map():
    """Map pins for the vendors that match the same filters as the search."""
    filters, errors = read_filters()
    if errors:
        return validation_error(errors)
    markers = []
    for vendor in search_vendors(filters):
        if vendor.latitude is None or vendor.longitude is None:
            continue
        markers.append({
            "id": vendor.id, "business_name": vendor.business_name, "category": vendor.category.name,
            "latitude": vendor.latitude, "longitude": vendor.longitude,
            "available_on_date": vendor.is_free_on(filters["date"]) if filters["date"] else None,
        })
    return jsonify(count=len(markers), markers=markers)


@bp.route("/vendors/<int:vendor_id>", methods=["GET"])
def vendor_detail(vendor_id):
    """The selected vendor's full profile: packages, add-ons, portfolio and booked dates.
    Optional: ?date=YYYY-MM-DD to see if the vendor is free that day."""
    vendor = visible_vendor(vendor_id)
    if vendor is None:
        return error("Vendor not found.", 404)
    day = parse_date(request.args.get("date", ""))
    return jsonify(vendor_detail_json(vendor, day))


@bp.route("/vendors/<int:vendor_id>/availability", methods=["GET"])
def vendor_availability(vendor_id):
    """Is this vendor free on the wedding date? ?date=YYYY-MM-DD"""
    vendor = visible_vendor(vendor_id)
    if vendor is None:
        return error("Vendor not found.", 404)
    day = parse_date(request.args.get("date", ""))
    if day is None:
        return validation_error({"date": "Use the format YYYY-MM-DD."})
    return jsonify(vendor_id=vendor.id, business_name=vendor.business_name,
                   date=day.isoformat(), available=vendor.is_free_on(day))


# ----- My Wedding shortlist (couple login needed) -----------------------------
def shortlist_json(item):
    return {**vendor_card_json(item.vendor, None), "added_at": item.created_at.isoformat(timespec="seconds")}


@bp.route("/shortlist", methods=["POST"])
@token_required(c.ROLE_COUPLE)
def add_to_shortlist():
    """Add to My Wedding: save a vendor to the couple's shortlist."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error(NO_JSON, 400)
    vendor_id = data.get("vendor_id")
    if not isinstance(vendor_id, int) or isinstance(vendor_id, bool):
        return validation_error({"vendor_id": "Send the vendor's id as a number."})
    vendor = visible_vendor(vendor_id)
    if vendor is None:
        return error("Vendor not found.", 404)
    if ShortlistItem.query.filter_by(user_id=g.user.id, vendor_id=vendor.id).first() is not None:
        return error(f"{vendor.business_name} is already in My Wedding.", 409)
    item = ShortlistItem(user_id=g.user.id, vendor=vendor)
    db.session.add(item)
    db.session.commit()
    return jsonify(message=f"{vendor.business_name} added to My Wedding.", vendor=shortlist_json(item)), 201


@bp.route("/shortlist", methods=["GET"])
@token_required(c.ROLE_COUPLE)
def list_shortlist():
    """The vendors the couple added to My Wedding."""
    items = (ShortlistItem.query.filter_by(user_id=g.user.id)
             .order_by(ShortlistItem.created_at.desc(), ShortlistItem.id.desc()).all())
    items = [item for item in items if visible_vendor(item.vendor_id) is not None]
    return jsonify(count=len(items), vendors=[shortlist_json(item) for item in items])


@bp.route("/shortlist/<int:vendor_id>", methods=["DELETE"])
@token_required(c.ROLE_COUPLE)
def remove_from_shortlist(vendor_id):
    """Remove a vendor from My Wedding."""
    item = ShortlistItem.query.filter_by(user_id=g.user.id, vendor_id=vendor_id).first()
    if item is None:
        return error("This vendor is not in My Wedding.", 404)
    name = item.vendor.business_name
    db.session.delete(item)
    db.session.commit()
    return jsonify(message=f"{name} removed from My Wedding.")
