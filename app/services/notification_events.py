"""Module 3, member 2: Notifications & Email Reminders - which events send a message.

Every message is an in-app notification plus an email (app/services/notifications.py).

    booking requests      listens to app/services/bookings.py (on_status_change), so the booking
                          code does not change: new request, accepted, declined, new date
                          suggested, rescheduled, cancelled, completed
    quote requests        new_quote_request()  (called from app/couple/quote_requests.py)
    deposits              deposit_paid()       (called by the payment pages after a payment is verified)
    vendor applications   vendor_decision()    (called from app/admin/routes.py)
    reviews               review_posted()      (called from app/services/reviews.py)
    reminders             app/services/reminders.py (checklist deadlines, wedding date)
"""
import logging

from flask import url_for

from .. import booking_models as b
from ..extensions import db
from ..models import Booking
from ..utils import format_bdt, format_date
from .bookings import on_status_change
from .notifications import notify

log = logging.getLogger("ayojon.notify")


def _couple(booking):
    return booking.project.owner


def _vendor_user(vendor):
    return vendor.user


# ----- booking requests -----------------------------------------------------------------
def booking_status_changed(booking, old_status, new_status, actor):
    """Listener for app/services/bookings.py. Runs after the booking change is saved."""
    couple = _couple(booking)
    vendor = booking.vendor
    day = format_date(booking.service_date, weekday=True)
    couple_link = url_for("couple.bookings") + f"#request-{booking.id}"
    vendor_link = url_for("vendor.booking_requests")

    if old_status is None:                                   # a new request
        notify(_vendor_user(vendor), "New booking request",
               f"{couple.name} asked to book {vendor.business_name} for {day} "
               f"({booking.guest_count} guests). Please accept, decline or suggest another date.",
               vendor_link)
        notify(couple, "Booking request sent",
               f"Your booking request to {vendor.business_name} for {day} was sent. "
               "We will let you know when the vendor answers.", couple_link)

    elif new_status == b.ACCEPTED and old_status == b.ALTERNATIVE:      # the couple took the new date
        notify(_vendor_user(vendor), "Booking rescheduled",
               f"{couple.name} accepted the date you suggested: {day}. The date is now blocked on your calendar.",
               vendor_link)
        notify(couple, "Booking rescheduled",
               f"Your booking with {vendor.business_name} is now on {day}.", couple_link)

    elif new_status == b.ACCEPTED:
        lines = f"{vendor.business_name} accepted your booking for {day}."
        financial = Booking.query.filter_by(booking_request_id=booking.id).first()
        if financial is not None and financial.status == "pending_deposit":
            lines += f" Pay the deposit of {format_bdt(financial.deposit_amount)} to confirm it."
        notify(couple, "Booking accepted", lines, couple_link)

    elif new_status == b.DECLINED:
        note = f" Their note: {booking.vendor_note}" if booking.vendor_note else ""
        notify(couple, "Booking declined",
               f"{vendor.business_name} cannot take your booking for {day}.{note}", couple_link)

    elif new_status == b.ALTERNATIVE:
        offer = format_date(booking.alternative_date, weekday=True)
        notify(couple, "Another date suggested",
               f"{vendor.business_name} cannot do {day} but offers {offer} instead. "
               "Open your bookings to accept the new date or cancel.", couple_link)

    elif new_status == b.CANCELLED:
        if actor == "vendor":
            notify(couple, "Booking cancelled by the vendor",
                   f"{vendor.business_name} cancelled your booking for {day}.", couple_link)
        else:
            notify(_vendor_user(vendor), "Booking cancelled",
                   f"{couple.name} cancelled the booking request for {day}.", vendor_link)

    elif new_status == b.COMPLETED:
        notify(couple, "Booking completed - please leave a review",
               f"{vendor.business_name} marked your booking for {day} as completed. "
               "Tell other couples how it went: give a star rating and a short review.",
               url_for("couple.review_form", booking_id=booking.id))
    else:
        return
    db.session.commit()


def register():
    on_status_change(booking_status_changed)


# ----- quote requests (Module 3, member 3) ------------------------------------------------
def new_quote_request(quote_request):
    """Tell the vendor about a new quote request. The caller commits."""
    notify(quote_request.vendor.user, "New quote request",
           f"{quote_request.couple.name} asked for a quotation for {format_date(quote_request.wedding_date)} "
           f"({quote_request.guest_count} guests). Reply with an itemized quotation.",
           url_for("vendor.quote_request_detail", request_id=quote_request.id))


# ----- deposits (Module 3, member 3 and Module 4 bKash) --------------------------------------
def deposit_paid(transaction):
    """Receipt for the couple and a note for the vendor after a deposit is verified. The caller commits."""
    booking = transaction.booking
    couple = booking.project.owner
    vendor = booking.vendor
    provider = {"bkash": "bKash", "sslcommerz": "SSLCOMMERZ", "demo": "demo payment"}.get(
        transaction.provider, transaction.provider)
    lines = [
        f"Payment received: {format_bdt(transaction.amount)} deposit for {vendor.business_name} "
        f"({format_date(booking.wedding_date)}).",
        f"Paid with: {provider}",
        f"Transaction id: {transaction.provider_transaction_id or '-'}",
        f"Reference: {transaction.merchant_reference}",
        f"Remaining balance: {format_bdt(booking.agreed_amount - booking.deposit_amount)}",
        "Your booking is confirmed.",
    ]
    link = url_for("couple.checkout", booking_id=booking.id)
    notify(couple, "Deposit paid - booking confirmed", " ".join(lines[:1] + lines[-1:]), link, email=False)
    from .mailer import email_user
    email_user(couple, f"Ayojon payment receipt {transaction.merchant_reference}", lines, link=link, kind="receipt")
    notify(vendor.user, "Deposit received",
           f"{couple.name} paid the {format_bdt(transaction.amount)} deposit for {format_date(booking.wedding_date)}. "
           "The booking is confirmed.", url_for("vendor.booking_requests"))


# ----- vendor applications (common workflow 2) ----------------------------------------------------
def vendor_decision(vendor):
    """Tell a vendor that their application was approved or rejected. The caller commits."""
    if vendor.status == "approved":
        notify(vendor.user, "Your business is approved",
               f"{vendor.business_name} is now verified and appears in Ayojon's vendor search. "
               "Add your packages and photos so couples can book you.", url_for("vendor.dashboard"))
    elif vendor.status == "rejected":
        notify(vendor.user, "Your application needs changes",
               f"Your application for {vendor.business_name} was not approved. "
               f"Reason: {vendor.rejection_reason}. You can fix it and apply again.", url_for("vendor.home"))


# ----- reviews (Module 3, member 1) ---------------------------------------------------------
def review_posted(review, is_new):
    """Tell the vendor about a new or changed review. The caller commits."""
    stars = "star" if review.rating == 1 else "stars"
    title = "New review" if is_new else "A review was updated"
    notify(review.vendor.user, title,
           f"{review.author_name} gave {review.vendor.business_name} {review.rating} {stars}.",
           url_for("main.vendor_detail", vendor_id=review.vendor_id) + "#reviews")
