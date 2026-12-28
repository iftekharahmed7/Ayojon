"""Pay-within-24-hours add-on.

When the vendor gives final approval, the financial Booking becomes "pending_deposit" (member 3's code).
From that moment the couple has HOLD_HOURS to pay the deposit. If they do not:
  - the booking request is cancelled with the normal cancel() of app/services/bookings.py, so the
    vendor's date is free for other couples again,
  - member 3's quote_booking_sync listener marks the financial booking "cancelled",
  - both sides get a notification.

Nothing in member 3's or member 2's files is changed. The clock starts the first time this code sees
the booking waiting for a deposit (on any page load, at most one minute after the vendor's approval).

sweep() does the work. It runs by itself at most once a minute, on page loads (app/couple/payment_hold_pages.py).
"""
import logging
from datetime import timedelta

from sqlalchemy import select

from .. import booking_models as b
from ..extensions import db
from ..models import Booking, utcnow
from ..payment_hold_models import CLOSED, OPEN, PAID, RELEASED, PaymentHold
from ..utils import format_bdt, format_date
from . import bookings as bookings_service
from .notifications import notify

log = logging.getLogger("ayojon.payment_hold")

HOLD_HOURS = 24


def hold_of(booking_id):
    return db.session.execute(select(PaymentHold).where(PaymentHold.booking_id == booking_id)).scalar_one_or_none()


def start_missing_holds():
    """Give every booking that waits for a deposit a 24-hour clock, once."""
    have = select(PaymentHold.booking_id)
    rows = db.session.execute(select(Booking).where(
        Booking.status == "pending_deposit", Booking.id.not_in(have))).scalars().all()
    for booking in rows:
        db.session.add(PaymentHold(booking_id=booking.id, pay_by=utcnow() + timedelta(hours=HOLD_HOURS)))
    if rows:
        db.session.commit()
    return len(rows)


def close_finished_holds():
    """Open holds whose booking was paid or ended some other way."""
    rows = db.session.execute(select(PaymentHold).where(PaymentHold.state == OPEN)).scalars().all()
    changed = 0
    for hold in rows:
        status = hold.booking.status
        if status == "pending_deposit":
            continue
        hold.state = PAID if status in ("confirmed", "completed") else CLOSED
        hold.closed_at = utcnow()
        changed += 1
    if changed:
        db.session.commit()
    return changed


def release_overdue():
    """Cancel bookings whose deposit was not paid in time. Returns how many were released."""
    now = utcnow()
    rows = db.session.execute(select(PaymentHold).where(
        PaymentHold.state == OPEN, PaymentHold.pay_by < now)).scalars().all()
    released = 0
    for hold in rows:
        financial = hold.booking
        if financial.status != "pending_deposit":
            continue                                    # paid a moment ago; close_finished_holds handles it
        request = financial.booking_request
        try:
            if request is not None and request.status == b.ACCEPTED:
                bookings_service.cancel(request, actor="system")     # frees the date, runs the listeners
            db.session.refresh(financial)
            if financial.status == "pending_deposit":    # no linked request, or the listener did not run
                financial.status = "cancelled"
            hold.state, hold.closed_at = RELEASED, utcnow()
            notify(financial.project.owner, "Date released - deposit not paid",
                   f"The deposit of {format_bdt(financial.deposit_amount)} for {financial.vendor.business_name} "
                   f"was not paid within {HOLD_HOURS} hours, so {format_date(financial.wedding_date, weekday=True)} "
                   "is no longer held for you. You can send a new booking request.", None)
            notify(financial.vendor.user, "Date released - deposit not paid",
                   f"{financial.project.owner.name} did not pay the deposit within {HOLD_HOURS} hours. "
                   f"{format_date(financial.wedding_date, weekday=True)} is free on your calendar again.", None)
            db.session.commit()
            released += 1
        except Exception:                               # one bad row must not stop the others
            db.session.rollback()
            log.exception("Could not release the hold %s", hold.id)
    return released


def sweep():
    start_missing_holds()
    close_finished_holds()
    return release_overdue()


def info(booking):
    """For templates: None when the booking is not waiting for a deposit, else what to show."""
    if booking is None or booking.status != "pending_deposit":
        return None
    hold = hold_of(booking.id)
    if hold is None:
        return None
    left = hold.pay_by - utcnow()
    seconds = max(int(left.total_seconds()), 0)
    hours, rest = divmod(seconds, 3600)
    return {"pay_by": hold.pay_by, "hours": hours, "minutes": rest // 60, "expired": seconds == 0,
            "hold_hours": HOLD_HOURS}
