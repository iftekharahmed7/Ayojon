"""Module 4: Ayojon AI planner and vendor matching (Gemini; Claude and OpenAI also work, see ai_chat.py).

The requirements say the planner "builds a practical plan grounded in real vendor listings and never
invents vendors, prices or availability". So the work is split:

1. Python finds the real options (candidates): approved vendors in the couple's city, free on the
   wedding date, with each package's real cost for this couple, ranked against a budget share.
2. The AI only chooses among those options by their id and explains the choice.
3. Python checks the answer: an id that was not offered is dropped, prices and dates always come
   from the database, never from the AI. Without an AI key, or if the AI fails, the same plan is
   made by simple rules (best rated option inside the budget share), so the page always works.
"""
import json
import logging
import re
from decimal import Decimal

from ..api.builder import bookable, package_cost
from ..models import ServiceCategory, VendorProfile, utcnow
from ..utils import format_bdt, format_date
from . import ai_chat
from .bookings import is_free

log = logging.getLogger("ayojon.ai")

# How a budget is usually split in a Bangladeshi wedding (percent). Used when the couple has no budget
# plan of their own (Budget Optimiser / Custom Package Builder); a category not listed gets the rest evenly.
DEFAULT_SHARES = {
    "Venue": 30, "Catering": 35, "Decoration": 12, "Photography": 8,
    "Cinematography": 5, "Makeup Artist": 6, "Mehendi Artist": 4,
}
OPTIONS_PER_CATEGORY = 4
MAX_WISHES = 500
MAX_REASON = 300
MAX_SUMMARY = 900
MAX_TIPS = 4
# Room for the whole JSON plan. Gemini's newer models also spend part of this on "thinking".
PLAN_TOKENS = 4096
PLAN_CHARS = 12000


# ----- 1. the real options ------------------------------------------------------------------
def budget_targets(project, categories, plan=None):
    """{category id: amount} - the couple's own budget plan if they have one, else DEFAULT_SHARES.

    categories: every active category (the shares are split over all of them)."""
    total = Decimal(project.total_budget)
    if plan is not None and plan.budgets:
        own = {row.category_id: Decimal(row.amount) for row in plan.budgets}
        if all(category.id in own for category in categories):
            return own
    known = {category.id: DEFAULT_SHARES[category.name] for category in categories if category.name in DEFAULT_SHARES}
    unknown = [category for category in categories if category.name not in DEFAULT_SHARES]
    left = max(100 - sum(DEFAULT_SHARES.values()), 0)
    shares = dict(known)
    for category in unknown:
        shares[category.id] = Decimal(left or 5) / len(unknown)
    scale = Decimal(sum(shares.values()) or 1)
    return {category_id: (total * Decimal(share) / scale).quantize(Decimal("1")) for category_id, share in shares.items()}


def candidates(project, categories, targets):
    """{category id: [option, ...]} best options first. Every option is a real package of a real vendor."""
    day = project.wedding_date
    result = {}
    for category in categories:
        vendors = (VendorProfile.query.filter_by(category_id=category.id, city=project.city, status="approved").all())
        options = []
        for vendor in vendors:
            if not bookable(vendor) or not vendor.packages or not is_free(vendor.id, day):
                continue
            costs = [(package_cost(package, project), package) for package in vendor.packages]
            inside = [row for row in costs if row[0] <= targets[category.id]]
            cost, package = max(inside, key=lambda row: row[0]) if inside else min(costs, key=lambda row: row[0])
            options.append({
                "package_id": package.id, "vendor_id": vendor.id, "vendor": vendor.business_name,
                "package": package.name, "cost": Decimal(cost).quantize(Decimal("0.01")),
                "per_guest": package.price_per_guest, "rating": vendor.rating_avg, "reviews": vendor.rating_count,
                "inclusions": [item.text for item in package.inclusions][:6],
                "within_budget": cost <= targets[category.id],
            })
        options.sort(key=lambda o: (not o["within_budget"], -(o["rating"] or 0), -o["reviews"],
                                    abs(o["cost"] - targets[category.id])))
        result[category.id] = options[:OPTIONS_PER_CATEGORY]
    return result


# ----- 2. asking the AI -------------------------------------------------------------------------
def _prompt(project, categories, targets, options, wishes, bangla):
    rules = [
        "You are the Ayojon wedding planner for Bangladesh. You build a plan from REAL vendor listings.",
        "Choose at most ONE option per category, ONLY from the options given below, by its package_id.",
        "Never invent vendors, prices, dates or availability. Every option given is free on the wedding date.",
        "Prefer options inside the category budget and with good ratings; respect the couple's wishes.",
        "Reply with ONLY a JSON object, no markdown, in this form:",
        '{"summary": "2-4 sentences about the whole plan", '
        '"picks": [{"package_id": 123, "reason": "one sentence why"}], '
        '"tips": ["short practical tip", "..."]}',
        f"Write summary, reasons and tips in {'Bangla' if bangla else 'English'}. Use taka (BDT) for money.",
    ]
    facts = {
        "wedding_date": format_date(project.wedding_date), "city": project.city,
        "tradition": project.tradition_label, "total_budget_bdt": float(project.total_budget),
        "guests": project.expected_guest_count,
        "categories": [{
            "category": category.name, "budget_bdt": float(targets[category.id]),
            "options": [{"package_id": o["package_id"], "vendor": o["vendor"], "package": o["package"],
                         "cost_bdt": float(o["cost"]), "rating": o["rating"], "reviews": o["reviews"],
                         "inside_budget": o["within_budget"], "includes": o["inclusions"]}
                        for o in options[category.id]],
        } for category in categories if options[category.id]],
    }
    question = "Wedding details and the options:\n" + json.dumps(facts, ensure_ascii=False)
    if wishes:
        question += "\n\nThe couple's wishes: " + wishes
    return "\n".join(rules), question


def _parse(text):
    """The JSON object inside the AI's answer, or None."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _clip(text, limit):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


# ----- 3. the plan -------------------------------------------------------------------------------
def make_plan(project, categories, wishes="", custom_plan=None, use_ai=True):
    """The plan to show. Never raises because of the AI."""
    wishes = _clip(wishes, MAX_WISHES)
    bangla = ai_chat.is_bangla(wishes) if wishes else False
    # Shares are worked out over every category, so planning only a few does not inflate their budget.
    targets = budget_targets(project, active_categories(), custom_plan)
    options = candidates(project, categories, targets)
    by_id = {o["package_id"]: (category_id, o) for category_id, rows in options.items() for o in rows}

    chosen, reasons, summary, tips, source, note = {}, {}, "", [], "rules", ""
    if use_ai and ai_chat.is_configured() and by_id:
        system_text, question = _prompt(project, categories, targets, options, wishes, bangla)
        try:
            data = _parse(ai_chat.ask(system_text, [("user", question)], max_tokens=PLAN_TOKENS, max_chars=PLAN_CHARS))
        except ai_chat.AIUnavailable as exc:
            data, note = None, exc.message
        if data is not None:
            for pick in data.get("picks") or []:
                if not isinstance(pick, dict):
                    continue
                try:
                    package_id = int(pick.get("package_id"))
                except (TypeError, ValueError):
                    continue
                if package_id not in by_id:             # not one of the real options: dropped
                    log.info("AI planner picked an id that was not offered; ignored")
                    continue
                category_id, option = by_id[package_id]
                if category_id not in chosen:
                    chosen[category_id] = option
                    reasons[category_id] = _clip(pick.get("reason"), MAX_REASON)
            summary = _clip(data.get("summary"), MAX_SUMMARY)
            tips = [_clip(tip, 200) for tip in (data.get("tips") or []) if isinstance(tip, str) and tip.strip()][:MAX_TIPS]
            source = "ai" if chosen else "rules"
            if not chosen:
                note = "The AI's answer could not be used, so the plan below was made by simple rules."
        elif not note:
            note = "The AI's answer could not be used, so the plan below was made by simple rules."

    if source == "rules":
        chosen, reasons = {}, {}
        for category in categories:
            if options[category.id]:
                chosen[category.id] = options[category.id][0]
                reasons[category.id] = ("Best rated vendor that is free on your date"
                                        + (" and inside this budget." if chosen[category.id]["within_budget"]
                                           else ". Every option here is above this budget share."))
        summary = ("These are the best-rated vendors in " + project.city + " who are free on "
                   + format_date(project.wedding_date) + ", chosen to fit each part of your budget.")
        tips = []

    rows = []
    for category in categories:
        option = chosen.get(category.id)
        rows.append({"category": category, "target": targets[category.id], "option": option,
                     "reason": reasons.get(category.id, ""), "alternatives": [o for o in options[category.id]
                                                                         if option is None or o["package_id"] != option["package_id"]][:2]})
    total = sum((row["option"]["cost"] for row in rows if row["option"]), Decimal("0"))
    return {
        "source": source, "provider": ai_chat.PROVIDER_LABELS.get(ai_chat.provider() or "", ""),
        "summary": summary, "tips": tips, "note": note, "rows": rows,
        "missing": [row["category"].name for row in rows if row["option"] is None],
        "total": total, "budget": Decimal(project.total_budget), "over": total > Decimal(project.total_budget),
        "made_at": utcnow(), "wishes": wishes,
    }


def active_categories():
    return ServiceCategory.query.filter_by(active=True).order_by(ServiceCategory.name).all()


def money(value):
    return format_bdt(value)
