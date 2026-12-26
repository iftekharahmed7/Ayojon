"""Synchronize Member 4 booking decisions with Member 3 financial bookings."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .. import booking_models as booking_status
from ..extensions import db
from ..models import Booking, CommissionLedger
from ..utils import get_setting
from .bookings import on_status_change


def sync_financial_booking(booking_request, old_status, new_status, actor):
    """Mirror booking-request decisions into the financial booking."""

    financial = Booking.query.filter_by(
        booking_request_id=booking_request.id
    ).first()

    # The request is initially created before its financial booking.
    if financial is None:
        return

    try:
        if new_status == booking_status.ACCEPTED:
            # Availability approval is not final booking approval.
            # Payment becomes available only after the vendor's separate
            # final approval of the couple's accepted quotation.
            financial.wedding_date = booking_request.service_date

        elif new_status == booking_status.ALTERNATIVE:
            # The couple must still decide whether to accept the proposed date.
            financial.status = "awaiting_vendor"

        elif new_status == booking_status.DECLINED:
            financial.status = "declined"

        elif new_status == booking_status.CANCELLED:
            financial.status = "cancelled"

        elif new_status == booking_status.COMPLETED:
            financial.status = "completed"

            # The unique booking_id constraint and this lookup prevent duplicates.
            existing_entry = CommissionLedger.query.filter_by(
                booking_id=financial.id
            ).first()

            if existing_entry is None:
                try:
                    rate = Decimal(str(get_setting("commission_rate")))
                except (InvalidOperation, TypeError, ValueError):
                    rate = Decimal("10")

                if not rate.is_finite() or rate < 0 or rate > 50:
                    rate = Decimal("10")

                gross = Decimal(str(financial.agreed_amount)).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP,
                )
                commission = (gross * rate / Decimal("100")).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP,
                )

                db.session.add(
                    CommissionLedger(
                        booking_id=financial.id,
                        vendor_id=financial.vendor_id,
                        category_id=financial.category_id,
                        gross_amount=gross,
                        commission_rate=rate,
                        commission_amount=commission,
                        vendor_net_amount=gross - commission,
                        status="pending",
                    )
                )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise


def register_quote_booking_sync():
    """Register the listener once, even if create_app() runs more than once."""
    on_status_change(sync_financial_booking)
