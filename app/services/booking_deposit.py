"""Booking deposit add-on: the vendor accepts a date -> the couple has 24 hours to pay a deposit.

  accepted   -> a BookingDeposit is created (unpaid, pay_by = now + 24 hours) and the couple is notified
  paid       -> the booking is confirmed, the vendor is told
  not paid   -> after pay_by the request is cancelled with bookings.cancel() (the date is free again)

It listens to on_status_change in app/services/bookings.py (nothing in other members' files is changed) and
uses member 3/4's payment gateway code (app/services/payment_gateway.py: bKash, or the demo page).
sweep() releases overdue deposits; it runs by itself at most once a minute, on page loads.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from flask import url_for
from sqlalchemy import select

from .. import booking_models as b
from ..booking_deposit_models import CLOSED, PAID, RELEASED, UNPAID, BookingDeposit
from ..extensions import db
from ..models import Booking, QuoteRequest, utcnow
from ..utils import format_bdt, format_date
from . import bookings as bookings_service
from . import payment_gateway
from .bookings import on_status_change
from .notifications import notify

log = logging.getLogger("ayojon.booking_deposit")

HOLD_HOURS = 24
DEPOSIT_RATE = Decimal("0.20")       # 20% of the estimated cost, like the quotation deposit
MIN_DEPOSIT = Decimal("1000")
FLAT_DEPOSIT = Decimal("5000")       # when the request has no estimated cost (no package chosen)


def needs_quote(request):
    """No package chosen = a custom price, so the couple asks for a quote instead of paying a fixed deposit."""
    return not request.package_name


def deposit_amount(request):
    if needs_quote(request):
        return Decimal("0")
    cost = Decimal(request.estimated_cost) if request.estimated_cost else None
    if cost is None or cost <= 0:
        return FLAT_DEPOSIT
    return max((cost * DEPOSIT_RATE).quantize(Decimal("0.01")), MIN_DEPOSIT)


def deposit_of(request_id):
    return db.session.execute(select(BookingDeposit).where(
        BookingDeposit.booking_request_id == request_id)).scalar_one_or_none()


# ----- accepted: start the 24 hours ---------------------------------------------------------------
def booking_changed(booking, old_status, new_status, actor):
    """Listener for app/services/bookings.py (runs after the change is saved)."""
    if new_status != b.ACCEPTED:
        return
    if deposit_of(booking.id) is not None:
        return
    db.session.add(BookingDeposit(booking_request_id=booking.id, amount=deposit_amount(booking),
                                  pay_by=utcnow() + timedelta(hours=HOLD_HOURS)))
    db.session.commit()
    row = deposit_of(booking.id)
    day = format_date(booking.service_date, weekday=True)
    if needs_quote(booking):
        text = (f"{booking.vendor.business_name} is free on {day} and we are holding it for you for {HOLD_HOURS} hours. "
                "Request a quote within that time to continue. If you do not, the date is released.")
        title = f"Date held for {HOLD_HOURS} hours - request a quote"
    else:
        text = (f"{booking.vendor.business_name} is free on {day}. Pay the deposit of {format_bdt(row.amount)} within "
                f"{HOLD_HOURS} hours to confirm it. If it is not paid, the date is released.")
        title = f"Pay within {HOLD_HOURS} hours to book your date"
    notify(booking.project.owner, title, text, url_for("couple.bookings") + f"#request-{booking.id}")
    db.session.commit()


def register():
    on_status_change(booking_changed)


# ----- paying -----------------------------------------------------------------------------------------
def can_pay(deposit):
    return deposit.state == UNPAID and not needs_quote(deposit.booking_request) and deposit.pay_by > utcnow() and deposit.booking_request.status == b.ACCEPTED


def mark_paid(deposit, transaction_id):
    deposit.state, deposit.transaction_id, deposit.paid_at = PAID, transaction_id, utcnow()
    request = deposit.booking_request
    notify(request.vendor.user, "Deposit received - booking confirmed",
           f"{request.project.owner.name} paid the deposit of {format_bdt(deposit.amount)}. "
           f"{format_date(request.service_date, weekday=True)} is confirmed.", None)
    notify(request.project.owner, "Booking confirmed",
           f"Your deposit of {format_bdt(deposit.amount)} was received. {request.vendor.business_name} is booked for "
           f"{format_date(request.service_date, weekday=True)}.", None)
    db.session.commit()


# ----- not paid: release the date ----------------------------------------------------------------------
def close_finished():
    """Unpaid deposits whose request is no longer accepted (cancelled, declined) or got a quote booking."""
    rows = db.session.execute(select(BookingDeposit).where(BookingDeposit.state == UNPAID)).scalars().all()
    changed = 0
    for deposit in rows:
        request = deposit.booking_request
        paid_elsewhere = db.session.execute(select(Booking.id).where(
            Booking.booking_request_id == request.id, Booking.status.in_(("confirmed", "completed")))).first()
        quote_started = needs_quote(request) and db.session.execute(select(QuoteRequest.id).where(
            QuoteRequest.booking_request_id == request.id)).first()
        if request.status != b.ACCEPTED or paid_elsewhere or quote_started:
            deposit.state = PAID if paid_elsewhere else CLOSED     # the quote flow takes over (member 3)
            changed += 1
    if changed:
        db.session.commit()
    return changed


def release_overdue():
    now = utcnow()
    rows = db.session.execute(select(BookingDeposit).where(
        BookingDeposit.state == UNPAID, BookingDeposit.pay_by < now)).scalars().all()
    released = 0
    for deposit in rows:
        request = deposit.booking_request
        try:
            if request.status == b.ACCEPTED:
                bookings_service.cancel(request, actor="system")          # frees the date
            deposit.state = RELEASED
            day = format_date(request.service_date, weekday=True)
            what = "asked for a quote" if needs_quote(request) else "paid the deposit"
            notify(request.project.owner, "Date released",
                   f"You did not {what} for {request.vendor.business_name} within {HOLD_HOURS} hours, so {day} "
                   "is no longer held for you. You can send a new booking request.", None)
            notify(request.vendor.user, "Date released",
                   f"{request.project.owner.name} did not {what} within {HOLD_HOURS} hours. {day} is free on your "
                   "calendar again.", None)
            db.session.commit()
            released += 1
        except Exception:
            db.session.rollback()
            log.exception("Could not release deposit %s", deposit.id)
    return released


def sweep():
    close_finished()
    return release_overdue()


# ----- for templates ---------------------------------------------------------------------------------------
def info(request):
    """What the bookings page shows for an accepted request: None, or a dict with state, amount, time left."""
    if request is None or request.status not in (b.ACCEPTED, b.COMPLETED):
        return None
    deposit = deposit_of(request.id)
    if deposit is None or deposit.state not in (UNPAID, PAID):
        return None
    quote = needs_quote(request)
    if quote and deposit.state == PAID:
        return None
    seconds = max(int((deposit.pay_by - utcnow()).total_seconds()), 0)
    hours, rest = divmod(seconds, 3600)
    return {"state": deposit.state, "amount": deposit.amount, "pay_by": deposit.pay_by, "hours": hours,
            "minutes": rest // 60, "expired": seconds == 0, "hold_hours": HOLD_HOURS, "request_id": request.id,
            "gateway": payment_gateway.provider_name(), "needs_quote": quote,
            "vendor_id": request.vendor_id, "day": request.service_date}     # "bkash", "demo" or None
