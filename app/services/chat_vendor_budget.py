"""Chatbot add-on: lets the AI chatbot answer "is this vendor in my budget?" with real data.

Python does all the finding and the arithmetic. The AI only phrases the answer from the facts block
made here, so it can never invent a vendor or a price. Without an AI key, canned_reply() gives the
same answer in plain words.

lookup(project, text) -> dict or None (None = the question is not about a vendor or a budget)
facts_block(result)   -> text added to the AI's instructions
canned_reply(result)  -> the same answer without AI
"""
import re
from decimal import Decimal
from difflib import SequenceMatcher

from sqlalchemy import select

from ..api.builder import bookable, package_cost
from ..extensions import db
from ..models import Ceremony, ServiceCategory, VendorProfile
from ..utils import format_bdt
from . import ai_planner, budget as budget_service
from .bookings import is_free

SUGGESTIONS = 3

# words in a question -> the category name (matched against ServiceCategory.name, ignoring case)
CATEGORY_WORDS = {
    "photograph": "Photography", "photo": "Photography", "camera": "Photography",
    "cinemat": "Cinematography", "video": "Cinematography",
    "makeup": "Makeup Artist", "make up": "Makeup Artist", "bridal artist": "Makeup Artist",
    "mehendi artist": "Mehendi Artist", "henna": "Mehendi Artist",
    "decor": "Decoration", "stage": "Decoration", "flower": "Decoration",
    "cater": "Catering", "food": "Catering", "menu": "Catering",
    "venue": "Venue", "hall": "Venue", "community center": "Venue",
}
# words in a question -> words that appear in the function's name
FUNCTION_WORDS = {
    "holud": ("holud", "haldi"), "haldi": ("holud", "haldi"), "halud": ("holud", "haldi"),
    "mehendi": ("mehendi", "mehedi"), "mehedi": ("mehendi", "mehedi"), "engagement": ("engagement",),
    "reception": ("reception", "bou bhaat"), "bou bhaat": ("reception", "bou bhaat"),
    "boubhat": ("reception", "bou bhaat"), "akd": ("akd", "nikah", "main"), "nikah": ("akd", "nikah", "main"),
    "main ceremony": ("main",),
}
BUDGET_WORDS = ("budget", "afford", "cheap", "expensive", "price", "cost", "within", "suggest", "recommend",
                "options", "range", "package", "how much", "can i get", "can we get", "vendor", "book")
LEAD = r"(?:is|are|does|do|can i afford|can we afford|will|what about|how about|check|is it ok|would)"
TAIL = (r"(?:(?:in|within|under|inside|fits?|fit in|fits in|affordable|cheap|too expensive|good for|ok for|okay for)\b"
        r"|\?|$)")


# ----- reading the question -----------------------------------------------------------------
def parse_amount(text):
    """'1 lakh' -> 100000, '1.5 lac' -> 150000, '50k' -> 50000, '2 crore' -> 20000000, '100000' -> 100000.
    Returns the first amount found, or None."""
    text = text.lower().replace(",", "").replace("৳", " ").replace("tk", " ").replace("bdt", " ")
    match = re.search(r"(\d+(?:\.\d+)?)\s*(lakh|lac|lakhs|lacs|crore|cr|k|thousand)\b", text)
    if match:
        unit = {"lakh": 100000, "lac": 100000, "lakhs": 100000, "lacs": 100000, "crore": 10000000,
                "cr": 10000000, "k": 1000, "thousand": 1000}[match.group(2)]
        return Decimal(match.group(1)) * unit
    match = re.search(r"\b(\d{5,9})\b", text)
    return Decimal(match.group(1)) if match else None


def _norm(text):
    text = text.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9 ]+", " ", text).split()


def _similar(a, b):
    return SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()


def find_vendor(text, vendors):
    """The vendor whose business name appears in the text (small spelling differences are fine)."""
    words = _norm(text)
    best, best_score = None, 0
    for vendor in vendors:
        name = _norm(vendor.business_name)
        if not name:
            continue
        size = len(name)
        for start in range(0, max(len(words) - size + 1, 1)):
            window = words[start:start + size]
            score = _similar(name, window)
            if score > best_score:
                best, best_score = vendor, score
    return best if best_score >= 0.8 else None


def unknown_name(text):
    """The name asked about when it is not in Ayojon: 'is Moon Light Studio in my budget' -> 'Moon Light Studio'."""
    match = re.search(rf"\b{LEAD}\s+(.+?)\s*{TAIL}", text.strip(), re.IGNORECASE)
    if not match:
        return None
    name = re.sub(r"^(the|a|an|my|this)\s+", "", match.group(1).strip(), flags=re.IGNORECASE)
    if name.lower() in ("it", "this", "that", "there", "any", "anyone") or len(name) < 3 or len(name.split()) > 6 or re.search(r"\b(budget|vendor|photographer)s?$", name, re.I):
        return None
    return name


def find_category(text, categories):
    low = text.lower()
    by_name = {category.name.lower(): category for category in categories}
    for category in categories:
        if category.name.lower() in low:
            return category
    for word, name in CATEGORY_WORDS.items():
        if word in low and name.lower() in by_name:
            return by_name[name.lower()]
    return None


def find_ceremony(text, ceremonies):
    low = text.lower()
    for ceremony in ceremonies:
        if ceremony.name.lower() in low:
            return ceremony
    for word, parts in FUNCTION_WORDS.items():
        if word in low:
            for ceremony in ceremonies:
                if any(part in ceremony.name.lower() for part in parts):
                    return ceremony
    return None


# ----- budgets (read from the Budget page's own data; nothing new is stored) ------------------
def _named(rows, ceremony):
    """Plans or scenarios whose name mentions the function, e.g. 'Holud Night' for Gaye Holud."""
    words = [w for w in re.split(r"[^a-z]+", ceremony.name.lower()) if w not in ("gaye", "main", "night", "")]
    words += [p for key, parts in FUNCTION_WORDS.items() if any(part in ceremony.name.lower() for part in parts)
              for p in (key,)]
    return [row for row in rows if any(word and word in row.name.lower() for word in words)]


def pick_budget(project, ceremony, category):
    """(amount, where it came from), or (None, why it is not set).

    - A function was asked about (Holud...): the Budget page's applied plan or saved scenario named after it.
    - No function: the applied plan's amount for the service."""
    if ceremony is not None:
        for scenario in _named(sorted(budget_service.scenarios_of(project), key=lambda s: (s.status != "applied", -s.id)),
                               ceremony):
            for item in scenario.items:
                if item.category_id == category.id and Decimal(item.amount) > 0:
                    return Decimal(item.amount), f"your budget scenario '{scenario.name}'"
        for plan in _named(budget_service.plans_of(project), ceremony):
            for row in plan.budgets:
                if row.category_id == category.id and Decimal(row.amount) > 0:
                    return Decimal(row.amount), f"your budget plan '{plan.name}'"
        return None, f"no {ceremony.name} budget has been added on the Budget page"
    plan = budget_service.plan_package(project)
    if plan is not None:
        for row in plan.budgets:
            if row.category_id == category.id and Decimal(row.amount) > 0:
                return Decimal(row.amount), f"your budget plan '{plan.name}'"
    return None, f"no {category.name} budget has been added on the Budget page"


def budget_missing(project, ceremony, category):
    return pick_budget(project, ceremony, category)[0] is None


# ----- vendors ------------------------------------------------------------------------------
def _best_fit(vendor, project, budget):
    """(cost, package, fits): the dearest package inside the budget, else the cheapest one."""
    costs = [(Decimal(package_cost(p, project)), p) for p in vendor.packages]
    if not costs:
        return None
    inside = [row for row in costs if row[0] <= budget]
    cost, package = max(inside, key=lambda r: r[0]) if inside else min(costs, key=lambda r: r[0])
    return cost, package, cost <= budget


def _row(vendor, project, budget):
    fit = _best_fit(vendor, project, budget)
    if fit is None:
        return None
    cost, package, fits = fit
    return {"vendor": vendor.business_name, "package": package.name, "cost": cost, "fits": fits,
            "rating": vendor.rating_avg, "reviews": vendor.rating_count,
            "inclusions": [i.text for i in package.inclusions][:4], "vendor_id": vendor.id}


def tiers(rows_all):
    """Price tier of each vendor from its cheapest package: lower third = Budget, middle = Mid-range, top = Premium."""
    prices = sorted(r["cheapest"] for r in rows_all)
    if not prices:
        return {}
    low, high = prices[len(prices) // 3], prices[(2 * len(prices)) // 3]
    out = {}
    for r in rows_all:
        out[r["vendor_id"]] = "Budget" if r["cheapest"] <= low else ("Premium" if r["cheapest"] >= high and len(prices) > 2 else "Mid-range")
    return out


def category_vendors(project, category, day):
    vendors = db.session.execute(select(VendorProfile).where(
        VendorProfile.category_id == category.id, VendorProfile.city == project.city,
        VendorProfile.status == "approved")).scalars().all()
    return [v for v in vendors if bookable(v) and v.packages and is_free(v.id, day)]


def lookup(project, text):
    categories = db.session.execute(select(ServiceCategory).where(ServiceCategory.active.is_(True))).scalars().all()
    ceremonies = db.session.execute(select(Ceremony).where(Ceremony.project_id == project.id)).scalars().all()
    all_vendors = db.session.execute(select(VendorProfile).where(VendorProfile.status == "approved")).scalars().all()

    vendor = find_vendor(text, all_vendors)
    category = find_category(text, categories) or (vendor.category if vendor else None)
    ceremony = find_ceremony(text, ceremonies)
    asked_name = None if vendor else unknown_name(text)
    low = text.lower()
    talks_money = any(word in low for word in BUDGET_WORDS)

    if vendor is None and asked_name is None and not (category and talks_money):
        return None                                              # an ordinary question: the AI answers as before
    if category is None and vendor is None:
        return {"kind": "need_category", "asked_name": asked_name, "ceremony": ceremony.name if ceremony else None}

    day = ceremony.date if ceremony else project.wedding_date
    if budget_missing(project, ceremony, category):
        return {"kind": "budget_not_set", "category": category.name, "ceremony": ceremony.name if ceremony else None,
                "source": pick_budget(project, ceremony, category)[1], "asked_name": asked_name or (vendor.business_name if vendor else None)}
    budget, source = pick_budget(project, ceremony, category)
    pool = category_vendors(project, category, day)
    everyone = [{"vendor_id": v.id, "cheapest": min(Decimal(package_cost(p, project)) for p in v.packages)}
                for v in pool]
    tier_of = tiers(everyone)

    rows = [r for r in (_row(v, project, budget) for v in pool) if r]
    for r in rows:
        r["tier"] = tier_of.get(r["vendor_id"], "Mid-range")
    fitting = sorted([r for r in rows if r["fits"]], key=lambda r: (-r["cost"], -(r["rating"] or 0)))
    result = {
        "category": category.name, "ceremony": ceremony.name if ceremony else None, "day": day,
        "budget": budget, "source": source, "asked_name": asked_name or (vendor.business_name if vendor else None),
        "city": project.city, "suggestions": [r for r in fitting if not (vendor and r["vendor_id"] == vendor.id)][:SUGGESTIONS],
        "cheapest_any": min((r["cost"] for r in rows), default=None), "vendor_row": None, "vendor_note": None,
    }
    if vendor is None:
        result["kind"] = "not_in_ayojon" if asked_name else "suggest"
    else:
        if not bookable(vendor) or not vendor.packages:
            result["kind"], result["vendor_note"] = "vendor_unavailable", "this vendor cannot be booked right now"
        elif not is_free(vendor.id, day):
            result["kind"], result["vendor_note"] = "vendor_unavailable", f"this vendor is already booked on {day:%d %B %Y}"
        else:
            row = _row(vendor, project, budget)
            row["tier"] = tier_of.get(vendor.id, "Mid-range")
            result["vendor_row"] = row
            result["kind"] = "vendor_fits" if row["fits"] else "vendor_over"
    return result


# ----- the answer ---------------------------------------------------------------------------
def _where(r):
    return f"{r['ceremony']} {r['category'].lower()}" if r["ceremony"] else r["category"].lower()


def _line(row):
    stars = f", rated {row['rating']:.1f} ({row['reviews']} reviews)" if row.get("rating") else ""
    return f"{row['vendor']} - {row['package']}, {format_bdt(row['cost'])} ({row.get('tier', '')}{stars})"


def facts_block(r):
    """Text added to the AI's instructions for this one question."""
    if r["kind"] == "budget_not_set":
        return ("\nVENDOR BUDGET CHECK: " + r["source"] + ". Tell the couple exactly that, kindly, and that they can add it "
                "on the Budget page so you can check vendors against it. Do not guess a budget and do not suggest vendor prices.")
    if r["kind"] == "need_category":
        return ("\nVENDOR BUDGET CHECK: the couple asks about a vendor, but Ayojon could not tell the service "
                "(photography, makeup, catering...). Ask which service they mean. Do not guess a vendor.")
    lines = ["", "VENDOR BUDGET CHECK (real data from Ayojon, worked out by the system for this question):",
             f"- Service: {r['category']}" + (f", function: {r['ceremony']}" if r["ceremony"] else ""),
             f"- Budget for it: {format_bdt(r['budget'])} (from {r['source']})",
             f"- Date checked for availability: {r['day']:%d %B %Y}, city {r['city']}"]
    kind = r["kind"]
    if kind == "vendor_fits":
        lines.append(f"- Asked vendor FITS the budget: {_line(r['vendor_row'])}")
    elif kind == "vendor_over":
        lines.append(f"- Asked vendor is OVER the budget. Its cheapest fitting option: {_line(r['vendor_row'])}")
    elif kind == "vendor_unavailable":
        lines.append(f"- Asked vendor ({r['asked_name']}) cannot be used: {r['vendor_note']}.")
    elif kind == "not_in_ayojon":
        lines.append(f"- '{r['asked_name']}' is NOT a vendor on Ayojon, so Ayojon has no price for it.")
    if r["suggestions"]:
        lines.append("- Real Ayojon vendors inside the budget, best match first:")
        lines += [f"  - {_line(s)}" for s in r["suggestions"]]
    else:
        lines.append("- No Ayojon vendor in this service has any package inside this budget"
                     + (f" (the cheapest costs {format_bdt(r['cheapest_any'])})." if r["cheapest_any"] else " that is free on the date."))
    lines += ["How to answer from this:",
              "- Use ONLY the vendors and prices above. Never add another vendor or number.",
              "- If the asked vendor is over budget, start with 'No' and say by how much it is over.",
              "- If the asked vendor is not on Ayojon, say so plainly and do not guess its price.",
              "- A small budget gets the lower-priced vendors above, a big budget the higher-priced ones; "
              "the list is already in that order, so just use it.",
              "- If nothing fits, say: Sorry, you can't afford this service in this budget 🙁. Then say the "
              "cheapest real price if given, and that the couple can raise this budget or choose fewer extras.",
              "- Keep it short and warm. Taka amounts as BDT."]
    return "\n".join(lines)


def canned_reply(r):
    """The same answer in plain words, used when the AI is not connected."""
    if r["kind"] == "budget_not_set":
        return f"Budget not set: {r['source']}. Add it on the Budget page and I can check vendors against it."
    if r["kind"] == "need_category":
        return "Which service do you mean - photography, makeup, catering, decoration or venue?"
    budget, where = format_bdt(r["budget"]), _where(r)
    kind = r["kind"]
    out = []
    if kind == "vendor_fits":
        out.append(f"Yes. {_line(r['vendor_row'])} fits your {where} budget of {budget}.")
    elif kind == "vendor_over":
        row = r["vendor_row"]
        out.append(f"No. {r['asked_name']} starts at {format_bdt(row['cost'])}, which is "
                   f"{format_bdt(row['cost'] - r['budget'])} over your {where} budget of {budget}.")
    elif kind == "vendor_unavailable":
        out.append(f"{r['asked_name']} cannot be used here: {r['vendor_note']}.")
    elif kind == "not_in_ayojon":
        out.append(f"I can't find a vendor called '{r['asked_name']}' on Ayojon, so I can't check its price. "
                   f"Your {where} budget is {budget}.")
    else:
        out.append(f"Your {where} budget is {budget}.")
    if r["suggestions"]:
        out.append("Real vendors inside it:")
        out += [f"- {_line(s)}" for s in r["suggestions"]]
    else:
        extra = f" The cheapest costs {format_bdt(r['cheapest_any'])}." if r["cheapest_any"] else ""
        out.append(f"Sorry, you can't afford {r['category'].lower()} in this budget 🙁.{extra} "
                   "You could raise this budget or choose a smaller package.")
    return "\n".join(out)
