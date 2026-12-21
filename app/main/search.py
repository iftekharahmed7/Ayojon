"""Module 2, feature 1: Vendor Search & Discovery with Maps (the search page).

The main filter is search_vendors() in app/api/search.py, so the website and the API always
find the same vendors. This file adds what only the page needs: reading the search form,
the keyword and rating filters, sorting, pages and the map pins.
"""
from decimal import Decimal, InvalidOperation

from flask import request, url_for
from flask_login import current_user

from .. import constants as c
from ..api.search import search_vendors
from ..models import ServiceCategory, ShortlistItem
from ..services.plans import featured_vendors
from ..utils import clean, format_bdt, parse_date, parse_int, today_bd

PER_PAGE = 8

SORT_OPTIONS = [
    ("rating", "Top rated"),
    ("price_low", "Price: low to high"),
    ("price_high", "Price: high to low"),
    ("name", "Name: A to Z"),
]
RATING_OPTIONS = [("4.5", "4.5 and up"), ("4", "4 and up"), ("3", "3 and up")]

# Everything the search form can send. Page links keep these and drop anything else.
SEARCH_FIELDS = ("q", "category", "city", "min_price", "max_price", "rating", "date", "available", "sort")


# ----- the couple who is searching --------------------------------------------
def searching_couple():
    """The logged-in couple, or None for visitors, vendors and admins."""
    return current_user if current_user.is_authenticated and current_user.is_couple else None


def wedding_day():
    """The couple's wedding date, if it has not passed yet."""
    couple = searching_couple()
    if couple is None or couple.project is None or couple.project.wedding_date < today_bd():
        return None
    return couple.project.wedding_date


def my_wedding_ids():
    """Ids of the vendors the couple already added to My Wedding."""
    couple = searching_couple()
    if couple is None:
        return set()
    return {item.vendor_id for item in ShortlistItem.query.filter_by(user_id=couple.id)}


# ----- reading the search form --------------------------------------------------
def read_price(name, errors):
    raw = request.args.get(name, "").replace(",", "").replace("৳", "").strip()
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


def read_day(errors):
    """The date to check. A couple's own wedding date is filled in until they change it."""
    if "date" not in request.args:
        return wedding_day()
    raw = request.args["date"].strip()
    if not raw:
        return None
    day = parse_date(raw)
    if day is None:
        errors["date"] = "Choose a date from the calendar."
    elif day < today_bd():
        errors["date"] = "Choose today or a later date."
        day = None
    return day


def read_search():
    """The search form from the URL. Returns (search, errors). A wrong value is left out of the search."""
    errors = {}
    args = request.args
    city = args.get("city", "")
    rating = args.get("rating", "")
    sort = args.get("sort", "")
    search = {
        "q": clean(args.get("q"), 80),
        "category_id": parse_int(args.get("category"), minimum=1),
        "city": city if city in c.CITIES else None,
        "min_price": read_price("min_price", errors),
        "max_price": read_price("max_price", errors),
        "rating": rating if rating in dict(RATING_OPTIONS) else "",
        "date": read_day(errors),
        "available_only": args.get("available") == "1",
        "sort": sort if sort in dict(SORT_OPTIONS) else SORT_OPTIONS[0][0],
    }
    if (search["min_price"] is not None and search["max_price"] is not None
            and search["min_price"] > search["max_price"]):
        errors["max_price"] = "The highest price must be more than the lowest price."
        search["min_price"] = search["max_price"] = None
    if search["available_only"] and search["date"] is None:
        errors.setdefault("date", "Choose a date to see who is free.")
        search["available_only"] = False
    return search, errors


# ----- finding vendors ------------------------------------------------------------
def _searchable_text(vendor):
    """Everything the keyword box looks through."""
    parts = [vendor.business_name, vendor.category.name, vendor.city, vendor.description]
    for package in vendor.packages:
        parts.append(package.name)
        parts += [item.text for item in package.inclusions]
    parts += [addon.name for addon in vendor.addons]
    return " ".join(parts).casefold()


def _sort_key(sort):
    def by_name(vendor):
        return vendor.business_name.casefold()

    def by_price_low(vendor):       # vendors without a price go last
        price = vendor.starting_price
        return (price is None, price or 0, by_name(vendor))

    def by_price_high(vendor):
        price = vendor.starting_price
        return (price is None, -(price or 0), by_name(vendor))

    def by_rating(vendor):          # best first, unrated vendors last
        return (vendor.rating_avg is None, -(vendor.rating_avg or 0), -vendor.rating_count, by_name(vendor))

    return {"name": by_name, "price_low": by_price_low, "price_high": by_price_high, "rating": by_rating}[sort]


def find_vendors(search):
    """Every approved vendor that matches the search, in the chosen order."""
    vendors = search_vendors(search)
    words = search["q"].casefold().split()
    if words:
        texts = {vendor.id: _searchable_text(vendor) for vendor in vendors}
        vendors = [vendor for vendor in vendors if all(word in texts[vendor.id] for word in words)]
    if search["rating"]:
        lowest = float(search["rating"])
        vendors = [vendor for vendor in vendors if vendor.rating_avg is not None and vendor.rating_avg >= lowest]
    return sorted(vendors, key=_sort_key(search["sort"]))


def price_text(vendor):
    package = vendor.starting_package
    if package is None:
        return "No packages listed yet"
    return f"From {format_bdt(package.price)}{' per guest' if package.price_per_guest else ''}"


def map_pins(vendors, day):
    """One map pin per vendor that has a location. The number is the vendor's place in the results."""
    return [
        {
            "id": vendor.id, "number": number, "lat": vendor.latitude, "lng": vendor.longitude,
            "name": vendor.business_name, "category": vendor.category.name, "city": vendor.city,
            "price": price_text(vendor), "free": vendor.is_free_on(day) if day else None,
            "url": url_for("main.vendor_detail", vendor_id=vendor.id),
        }
        for number, vendor in enumerate(vendors, start=1) if vendor.is_on_map
    ]


def map_city(search, vendors):
    """The map opens on the couple's wedding city, when it has a vendor to show. Empty = show every pin."""
    couple = searching_couple()
    if search["city"] or couple is None or couple.project is None:
        return ""
    cities = {vendor.city for vendor in vendors if vendor.is_on_map}
    return couple.project.city if couple.project.city in cities and len(cities) > 1 else ""


# ----- the page ---------------------------------------------------------------------
def search_page():
    """Everything main/vendors.html needs."""
    search, errors = read_search()
    vendors = find_vendors(search)
    pages = max((len(vendors) + PER_PAGE - 1) // PER_PAGE, 1)
    page = min(parse_int(request.args.get("page"), minimum=1) or 1, pages)
    start = (page - 1) * PER_PAGE
    link_args = {name: request.args[name] for name in SEARCH_FIELDS if name in request.args}
    return {
        "search": search, "errors": errors,
        "vendors": vendors[start:start + PER_PAGE], "first_number": start + 1, "total": len(vendors),
        "page": page, "pages": pages,
        "page_links": [(number, url_for("main.vendors", **link_args, page=number)) for number in range(1, pages + 1)],
        "pins": map_pins(vendors, search["date"]),
        # Module 3 vendor plans: paid vendors that match this search, shown in a box marked "Ad".
        "featured": featured_vendors(vendors) if page == 1 else [],
        "map_city": map_city(search, vendors),
        "categories": ServiceCategory.query.filter_by(active=True).order_by(ServiceCategory.name).all(),
        "sort_options": SORT_OPTIONS, "rating_options": RATING_OPTIONS,
        "my_wedding": my_wedding_ids(), "wedding_day": wedding_day(),
        "filtered": any(request.args.get(name) for name in SEARCH_FIELDS if name != "sort"),
    }


def date_to_check():
    """The date on a vendor's profile page: the one in the URL, or the couple's wedding date."""
    errors = {}
    day = read_day(errors)
    return day, errors.get("date")
