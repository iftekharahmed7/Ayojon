"""The rules for booking requests (Module 3, feature 4).

The pages in app/couple/bookings.py and app/vendor/bookings.py only read the form and call the
functions here, so every rule lives in one place and an API can reuse them later.

HOOK FOR NOTIFICATIONS (Module 3, member 2): every status change calls the functions registered with
on_status_change, after the change is saved. Example, in your own file:

    from app.services.bookings import on_status_change

    @on_status_change
    def send_booking_email(booking, old_status, new_status, actor):
        ...   # actor is "couple" or "vendor"; a new request has old_status None

An error inside a listener is logged and never breaks the booking.
"""
import logging
from datetime import date
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from .. import booking_models as b
from ..booking_models import BookingRequest
from ..extensions import db
from ..models import VendorBookedDate, utcnow
from ..utils import format_date, today_bd

log = logging.getLogger(__name__)

MAX_ALIVE_PER_COUPLE = 30      # open requests one couple can have at the same time
MAX_GUESTS = 5000
MAX_MESSAGE = 1000


class BookingError(Exception):
    """A rule was broken. `message` is safe to show to the user; `field` names the form field."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


# ----- listeners (the hook for notifications) --------------------------------------------
_listeners = []


def on_status_change(callback):
    """Register callback(booking, old_status, new_status, actor). Can be used as a decorator."""
    if callback not in _listeners:
        _listeners.append(callback)
    return callback


def _announce(booking, old_status, actor):
    for callback in list(_listeners):
        try:
            callback(booking, old_status, booking.status, actor)
        except Exception:                       # a broken listener must never break a booking
            log.exception("A booking listener failed")


# ----- the vendor's calendar ------------------------------------------------------------------
def holding_booking(vendor_id, day, ignore_id=None):
    """The accepted or completed booking that holds this date for this vendor, or None."""
    query = BookingRequest.query.filter(
        BookingRequest.vendor_id == vendor_id, BookingRequest.service_date == day,
        BookingRequest.status.in_(b.HOLDS_DATE))
    if ignore_id is not None:
        query = query.filter(BookingRequest.id != ignore_id)
    return query.first()


def is_free(vendor_id, day, ignore_id=None):
    """True when the vendor has no blocked date and no accepted booking on this day."""
    blocked = VendorBookedDate.query.filter_by(vendor_id=vendor_id, date=day).first() is not None
    return not blocked and holding_booking(vendor_id, day, ignore_id) is None


def _block(vendor_id, day):
    if VendorBookedDate.query.filter_by(vendor_id=vendor_id, date=day).first() is None:
        db.session.add(VendorBookedDate(vendor_id=vendor_id, date=day))


def _release(booking):
    """Free the booking's date, unless another accepted booking still needs it."""
    if holding_booking(booking.vendor_id, booking.service_date, ignore_id=booking.id) is None:
        VendorBookedDate.query.filter_by(vendor_id=booking.vendor_id, date=booking.service_date).delete()


def _save(booking, old_status, actor):
    try:
        db.session.commit()
    except IntegrityError:                      # two people took the same date at the same moment
        db.session.rollback()
        raise BookingError("That date was just taken. Please refresh the page and try again.") from None
    _announce(booking, old_status, actor)
    return booking


def _need(booking, statuses, what):
    if booking.status not in statuses:
        raise BookingError(f"This request is {booking.status_label.lower()}, so you cannot {what}.")


# ----- the couple asks -------------------------------------------------------------------------
def estimate(package, guests):
    """What a package costs for this many guests (per-guest prices are multiplied)."""
    if package is None:
        return None
    return package.price * guests if package.price_per_guest else package.price


def create_request(project, vendor, day, guests, message, package=None):
    """A new pending request. Raises BookingError when something is wrong."""
    if day is None:
        raise BookingError("Choose a date.", "date")
    if day < today_bd():
        raise BookingError("Choose today or a later date.", "date")
    if guests is None or not 1 <= guests <= MAX_GUESTS:
        raise BookingError(f"Enter the number of guests, from 1 to {MAX_GUESTS}.", "guests")
    if len(message) > MAX_MESSAGE:
        raise BookingError(f"Please keep the message under {MAX_MESSAGE} characters.", "message")
    if package is not None and package.vendor_id != vendor.id:
        raise BookingError("Choose one of this vendor's packages.", "package")
    if not is_free(vendor.id, day):
        raise BookingError(f"{vendor.business_name} is not free on {format_date(day)}. Try another date.", "date")
    open_requests = BookingRequest.query.filter(BookingRequest.project_id == project.id,
                                                BookingRequest.status.in_(b.ALIVE))
    if open_requests.filter(BookingRequest.vendor_id == vendor.id, BookingRequest.service_date == day).first():
        raise BookingError("You already have a request to this vendor for that date.", "date")
    if open_requests.count() >= MAX_ALIVE_PER_COUPLE:
        raise BookingError(f"You can have up to {MAX_ALIVE_PER_COUPLE} open requests. Cancel one first.")

    cost = estimate(package, guests)
    booking = BookingRequest(
        project=project, vendor=vendor, package=package, service_date=day, guest_count=guests, message=message,
        package_name=package.name if package is not None else "",
        estimated_cost=Decimal(cost).quantize(Decimal("0.01")) if cost is not None else None,
        status=b.PENDING)
    db.session.add(booking)
    return _save(booking, None, "couple")


# ----- the vendor answers ------------------------------------------------------------------------
def accept(booking):
    """The vendor says yes. The date is blocked on the calendar."""
    _need(booking, (b.PENDING,), "accept it")
    if booking.service_date < today_bd():
        raise BookingError("That date has already passed.")
    if not is_free(booking.vendor_id, booking.service_date, ignore_id=booking.id):
        raise BookingError(f"{format_date(booking.service_date)} is already booked. "
                           "Suggest another date or decline this request.")
    old = booking.status
    booking.status = b.ACCEPTED
    booking.decided_at = utcnow()
    _block(booking.vendor_id, booking.service_date)
    return _save(booking, old, "vendor")


def decline(booking, note=""):
    _need(booking, (b.PENDING,), "decline it")
    old = booking.status
    booking.status = b.DECLINED
    booking.vendor_note = note
    booking.decided_at = utcnow()
    return _save(booking, old, "vendor")


def propose_alternative(booking, day, note=""):
    """The vendor suggests another date. The couple decides."""
    _need(booking, (b.PENDING,), "suggest another date")
    if day is None:
        raise BookingError("Choose the date you can offer.", "date")
    if day < today_bd():
        raise BookingError("Choose today or a later date.", "date")
    if day == booking.service_date:
        raise BookingError("That is the date the couple already asked for. Accept the request instead.", "date")
    if not is_free(booking.vendor_id, day, ignore_id=booking.id):
        raise BookingError(f"You are not free on {format_date(day)}. Choose a free date.", "date")
    old = booking.status
    booking.status = b.ALTERNATIVE
    booking.alternative_date = day
    booking.vendor_note = note
    booking.decided_at = utcnow()
    return _save(booking, old, "vendor")


def complete(booking):
    """The vendor marks an accepted booking as done (only once its date has come)."""
    _need(booking, (b.ACCEPTED,), "mark it completed")
    if booking.service_date > today_bd():
        raise BookingError(f"You can mark this completed from {format_date(booking.service_date)}.")
    old = booking.status
    booking.status = b.COMPLETED
    booking.completed_at = utcnow()
    return _save(booking, old, "vendor")


# ----- the couple answers or cancels ------------------------------------------------------------------
def accept_alternative(booking):
    """The couple takes the date the vendor suggested. The booking becomes accepted."""
    _need(booking, (b.ALTERNATIVE,), "accept a new date")
    day = booking.alternative_date
    if day is None or day < today_bd():
        raise BookingError("That date has already passed.")
    if not is_free(booking.vendor_id, day, ignore_id=booking.id):
        raise BookingError(f"The vendor is no longer free on {format_date(day)}.")
    clash = BookingRequest.query.filter(
        BookingRequest.project_id == booking.project_id, BookingRequest.vendor_id == booking.vendor_id,
        BookingRequest.service_date == day, BookingRequest.status.in_(b.ALIVE),
        BookingRequest.id != booking.id).first()
    if clash is not None:
        raise BookingError("You already have a request to this vendor for that date.")
    old = booking.status
    booking.service_date = day
    booking.alternative_date = None
    booking.status = b.ACCEPTED
    booking.decided_at = utcnow()
    _block(booking.vendor_id, day)
    return _save(booking, old, "couple")


def cancel(booking, actor="couple"):
    """The couple cancels an open request or booking. A vendor can cancel only an accepted booking."""
    allowed = (b.ACCEPTED,) if actor == "vendor" else b.ALIVE
    _need(booking, allowed, "cancel it")
    old = booking.status
    booking.status = b.CANCELLED
    booking.alternative_date = None
    if old == b.ACCEPTED:
        _release(booking)
    return _save(booking, old, actor)


# ----- lists and the month view ------------------------------------------------------------------------
def requests_of_project(project_id):
    return (BookingRequest.query.filter_by(project_id=project_id)
            .order_by(BookingRequest.service_date, BookingRequest.id).all())


def requests_of_vendor(vendor_id):
    return (BookingRequest.query.filter_by(vendor_id=vendor_id)
            .order_by(BookingRequest.service_date, BookingRequest.id).all())


def month_days(vendor_id, first, last):
    """What is on the vendor's calendar between two dates (inclusive).

    Returns {date: {"booking": accepted/completed BookingRequest or None,
                    "blocked": VendorBookedDate or None,      # a date the vendor marked as busy
                    "pending": [BookingRequest, ...]}}        # requests waiting for an answer
    """
    days = {}

    def slot(day):
        return days.setdefault(day, {"booking": None, "blocked": None, "pending": []})

    for row in VendorBookedDate.query.filter(VendorBookedDate.vendor_id == vendor_id,
                                             VendorBookedDate.date >= first, VendorBookedDate.date <= last):
        slot(row.date)["blocked"] = row
    for row in BookingRequest.query.filter(BookingRequest.vendor_id == vendor_id,
                                           BookingRequest.service_date >= first,
                                           BookingRequest.service_date <= last,
                                           BookingRequest.status.in_(b.HOLDS_DATE + (b.PENDING,))):
        if row.status == b.PENDING:
            slot(row.service_date)["pending"].append(row)
        else:
            slot(row.service_date)["booking"] = row
    return days


def clamp_month(value, today=None):
    """'2026-12' -> (2026, 12). Anything wrong gives the current month. Limited to a sensible range."""
    today = today or today_bd()
    try:
        year, month = (int(part) for part in (value or "").split("-"))
        first = date(year, month, 1)
    except ValueError:
        return today.year, today.month
    if not (today.year - 1 <= first.year <= today.year + 5):
        return today.year, today.month
    return first.year, first.month
