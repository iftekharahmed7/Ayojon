"""Module 3, member 1: Vendor Plans & Featured Listings - the rules.

Plans
  Free      basic listing, MAX_PORTFOLIO_PHOTOS photos
  Standard  featured placement in search (labelled as an ad), more photos, analytics
  Premium   featured above Standard, the most photos, analytics
The admin sets the monthly prices (settings page). Vendors pay through bKash (Module 4,
app/services/payment_gateway.py), get a confirmation page and an emailed receipt.

Buying the same plan again adds the months after the current end date. Buying the other paid plan
starts it today and replaces the old one (the vendor is warned before paying).
"""
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation

from flask import current_app, session, url_for
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from .. import booking_models as b
from .. import constants as c
from ..booking_models import BookingRequest
from ..extensions import db
from ..models import QuoteRequest, utcnow
from ..plan_models import CANCELLED, FAILED, PAID, PENDING, PlanPayment, VendorProfileView
from ..utils import BD_TZ, format_bdt, format_date, get_setting, today_bd
from . import payment_gateway as gateway

FEATURES = {
    c.PLAN_FREE: ["Basic listing in vendor search", "Packages, add-ons and booking requests"],
    c.PLAN_STANDARD: ["Featured in search results (shown as an ad)", "More portfolio photos",
                      "Analytics: profile views, quote requests and bookings"],
    c.PLAN_PREMIUM: ["Featured first, above Standard vendors (shown as an ad)", "The most portfolio photos",
                     "Analytics: profile views, quote requests and bookings"],
}
FEATURED_ORDER = {c.PLAN_PREMIUM: 0, c.PLAN_STANDARD: 1}
MAX_FEATURED_SHOWN = 3
ANALYTICS_DAYS = 30
PENDING_TIMEOUT = timedelta(minutes=30)     # an unfinished bKash payment is given up after this


class PlanError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


# ----- what plan a vendor is on ------------------------------------------------
def current_plan(profile, today=None):
    """The plan that applies today. A paid plan whose end date has passed counts as Free."""
    today = today or today_bd()
    if profile.plan in c.PAID_PLANS and profile.plan_expires_on is not None and profile.plan_expires_on >= today:
        return profile.plan
    return c.PLAN_FREE


def plan_label(plan):
    return c.PLAN_LABELS.get(plan, plan)


def is_featured(profile):
    return current_plan(profile) in c.PAID_PLANS


def has_analytics(profile):
    return current_plan(profile) in c.PAID_PLANS


def photo_limit(profile=None, plan=None):
    plan = plan or (current_plan(profile) if profile is not None else c.PLAN_FREE)
    config = current_app.config
    return {
        c.PLAN_STANDARD: config["MAX_PORTFOLIO_PHOTOS_STANDARD"],
        c.PLAN_PREMIUM: config["MAX_PORTFOLIO_PHOTOS_PREMIUM"],
    }.get(plan, config["MAX_PORTFOLIO_PHOTOS"])


def monthly_price(plan):
    """The admin's price for one month of a paid plan."""
    try:
        price = Decimal(str(get_setting(c.PLAN_PRICE_SETTING[plan])))
    except (InvalidOperation, KeyError):
        price = Decimal(c.SETTING_DEFAULTS[c.PLAN_PRICE_SETTING[plan]][1])
    return max(price, Decimal("0")).quantize(Decimal("0.01"))


def plan_cards(profile):
    """Everything the plans page shows for each plan."""
    now = current_plan(profile)
    cards = []
    for plan, label in c.PLANS:
        cards.append({
            "plan": plan, "label": label, "current": plan == now,
            "price": None if plan == c.PLAN_FREE else monthly_price(plan),
            "photos": photo_limit(plan=plan), "features": FEATURES[plan],
        })
    return cards


def period_for(profile, plan, months, today=None):
    """(first day, last day) a new payment would cover."""
    today = today or today_bd()
    active = current_plan(profile, today)
    if active == plan and profile.plan_expires_on is not None:
        start = profile.plan_expires_on + timedelta(days=1)       # add on after the current plan
    else:
        start = today
    return start, start + timedelta(days=months * c.PLAN_DAYS_PER_MONTH - 1)


def switch_warning(profile, plan, today=None):
    """A sentence when buying this plan replaces days left on the other paid plan, else None."""
    today = today or today_bd()
    active = current_plan(profile, today)
    if active in c.PAID_PLANS and active != plan:
        days_left = (profile.plan_expires_on - today).days + 1
        return (f"You still have {days_left} day{'s' if days_left != 1 else ''} of {plan_label(active)}. "
                f"{plan_label(plan)} starts today and replaces it. The unused days are not refunded.")
    return None


# ----- paying for a plan --------------------------------------------------------
def start_payment(profile, plan, months):
    """Create a pending payment and return (payment, url to send the vendor to)."""
    if plan not in c.PAID_PLANS:
        raise PlanError("Choose the Standard or Premium plan.")
    if months not in c.PLAN_MONTH_OPTIONS:
        raise PlanError("Choose how many months to pay for.")
    amount = monthly_price(plan) * months
    _expire_stale_payments(profile)
    if PlanPayment.query.filter_by(vendor_id=profile.id, status=PENDING).first() is not None:
        raise PlanError("You already have a payment waiting. Finish it or wait a few minutes before trying again.")

    payment = PlanPayment(vendor=profile, plan=plan, months=months, amount=amount,
                          invoice_number=gateway.new_invoice_number("PLAN"), provider="free", status=PENDING)
    if amount == 0:                                  # the admin made this plan free
        db.session.add(payment)
        complete_payment(payment, trx_id=None)
        return payment, url_for("vendor.plan_receipt", payment_id=payment.id)

    try:
        provider, payment_id, redirect_url = gateway.start(
            amount, payment.invoice_number, url_for("vendor.plan_callback", _external=True),
            payer_reference=profile.contact_phone or "Ayojon")
    except gateway.GatewayError as exc:
        raise PlanError(exc.message) from None
    payment.provider, payment.payment_id = provider, payment_id
    db.session.add(payment)
    db.session.commit()
    return payment, redirect_url


def _expire_stale_payments(profile):
    cutoff = utcnow() - PENDING_TIMEOUT
    for row in PlanPayment.query.filter(PlanPayment.vendor_id == profile.id, PlanPayment.status == PENDING,
                                        PlanPayment.created_at < cutoff):
        row.status = FAILED


def finish_payment(payment, status):
    """After bKash (or the demo page) sends the vendor back. Returns (paid, message)."""
    if payment.status == PAID:
        return True, "This payment was already received."
    if payment.status != PENDING:
        return False, "This payment is closed. Please start a new one."
    paid, trx_id, message = gateway.finish(payment.provider, payment.payment_id, status, payment.amount)
    if paid:
        complete_payment(payment, trx_id)
        return True, message
    payment.status = CANCELLED if status == "cancel" else FAILED
    db.session.commit()
    return False, message


def complete_payment(payment, trx_id):
    """Mark the payment paid, switch the vendor's plan on, and send the receipt."""
    profile = payment.vendor
    start, end = period_for(profile, payment.plan, payment.months)
    payment.status, payment.trx_id, payment.paid_at = PAID, trx_id, utcnow()
    payment.period_start, payment.period_end = start, end
    profile.plan, profile.plan_expires_on = payment.plan, end
    _send_receipt(payment)
    try:
        db.session.commit()
    except IntegrityError:                    # the same bKash transaction was recorded twice
        db.session.rollback()
        raise PlanError("This payment was already recorded.") from None


def _send_receipt(payment):
    from .mailer import email_user
    from .notifications import notify
    profile = payment.vendor
    provider = gateway.PROVIDER_LABELS.get(payment.provider, payment.provider)
    lines = [
        "Thank you. Your payment was received.",
        "",
        f"Receipt number: {payment.invoice_number}",
        f"Business: {profile.business_name}",
        f"Plan: {plan_label(payment.plan)}, {payment.months} month{'s' if payment.months != 1 else ''}",
        f"Covers: {format_date(payment.period_start)} to {format_date(payment.period_end)}",
        f"Amount: {format_bdt(payment.amount)}",
        f"Paid with: {provider}",
        f"Transaction id: {payment.trx_id or '-'}",
    ]
    link = url_for("vendor.plan_receipt", payment_id=payment.id) if payment.id else url_for("vendor.plan")
    email_user(profile.user, f"Ayojon receipt {payment.invoice_number}", lines, link=link, kind="receipt")
    payment.receipt_emailed = True
    notify(profile.user, f"{plan_label(payment.plan)} plan is active",
           f"Your {plan_label(payment.plan)} plan runs until {format_date(payment.period_end)}. "
           "The receipt was emailed to you.", link, email=False)


# ----- search ---------------------------------------------------------------------
def featured_vendors(vendors, limit=MAX_FEATURED_SHOWN):
    """Paid vendors among the search results, Premium first, for the 'Featured' box (an ad)."""
    paid = [vendor for vendor in vendors if is_featured(vendor)]
    paid.sort(key=lambda vendor: (FEATURED_ORDER[current_plan(vendor)], -(vendor.rating_avg or 0),
                                  vendor.business_name.casefold()))
    return paid[:limit]


# ----- analytics --------------------------------------------------------------------
def record_view(profile):
    """Count one view of a vendor's public page (once per visitor per day)."""
    today = today_bd()
    seen = session.get("viewed_vendors") or {}
    if seen.get("day") != today.isoformat():
        seen = {"day": today.isoformat(), "ids": []}
    if profile.id in seen["ids"]:
        return
    seen["ids"] = (seen["ids"] + [profile.id])[-200:]
    session["viewed_vendors"] = seen
    row = VendorProfileView.query.filter_by(vendor_id=profile.id, day=today).first()
    if row is None:
        try:
            with db.session.begin_nested():
                db.session.add(VendorProfileView(vendor_id=profile.id, day=today, views=1))
        except IntegrityError:                  # another visitor created today's row first
            VendorProfileView.query.filter_by(vendor_id=profile.id, day=today).update(
                {"views": VendorProfileView.views + 1})
    else:
        row.views = VendorProfileView.views + 1
    db.session.commit()


def analytics(profile, days=ANALYTICS_DAYS):
    """Numbers for the vendor's analytics page, for the last `days` days (today included)."""
    today = today_bd()
    first = today - timedelta(days=days - 1)
    # created_at is stored in UTC; the days are Bangladesh days.
    start_dt = datetime.combine(first, time.min, BD_TZ).astimezone(timezone.utc).replace(tzinfo=None)
    daily = {first + timedelta(days=n): {"views": 0, "quotes": 0, "bookings": 0} for n in range(days)}

    for row in VendorProfileView.query.filter(VendorProfileView.vendor_id == profile.id,
                                              VendorProfileView.day >= first):
        if row.day in daily:
            daily[row.day]["views"] = row.views

    def count_by_day(model, key):
        rows = (db.session.query(model.created_at).filter(model.vendor_id == profile.id,
                                                          model.created_at >= start_dt).all())
        for (created,) in rows:
            day = created.replace(tzinfo=timezone.utc).astimezone(BD_TZ).date()
            if day in daily:
                daily[day][key] += 1

    count_by_day(QuoteRequest, "quotes")
    count_by_day(BookingRequest, "bookings")

    totals = {key: sum(day[key] for day in daily.values()) for key in ("views", "quotes", "bookings")}
    accepted = (BookingRequest.query.filter(BookingRequest.vendor_id == profile.id,
                                            BookingRequest.created_at >= start_dt,
                                            BookingRequest.status.in_(b.HOLDS_DATE)).count())
    all_time_views = (db.session.query(func.coalesce(func.sum(VendorProfileView.views), 0))
                      .filter(VendorProfileView.vendor_id == profile.id).scalar())
    asked = totals["quotes"] + totals["bookings"]
    return {
        "first": first, "last": today, "days": days,
        "daily": [(day, values) for day, values in sorted(daily.items())],
        "totals": totals, "accepted": accepted, "all_time_views": int(all_time_views or 0),
        "request_rate": round(100 * asked / totals["views"], 1) if totals["views"] else None,
        "busiest": max(values["views"] for values in daily.values()) if daily else 0,
    }


def recent_payments(profile, limit=10):
    return (PlanPayment.query.filter_by(vendor_id=profile.id)
            .order_by(PlanPayment.created_at.desc(), PlanPayment.id.desc()).limit(limit).all())
