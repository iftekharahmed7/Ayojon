"""When booking payments are due. Shared by Calendar Sync and the email reminders (Module 3, member 2).

The deposit (20% of the quotation, Module 3 member 3) is due within DEPOSIT_DUE_DAYS of the vendor
accepting the booking, and never later than the day before the service. The rest of the money is
due BALANCE_DUE_DAYS_BEFORE the service, like the checklist task "Settle the remaining vendor payments".
"""
from datetime import timedelta

DEPOSIT_DUE_DAYS = 7
BALANCE_DUE_DAYS_BEFORE = 1


def deposit_due_date(booking, accepted_on):
    """booking: a financial Booking waiting for its deposit. accepted_on: the date the vendor said yes."""
    last_day = booking.wedding_date - timedelta(days=1)
    due = accepted_on + timedelta(days=DEPOSIT_DUE_DAYS)
    return max(min(due, last_day), accepted_on)


def balance_due_date(booking):
    return booking.wedding_date - timedelta(days=BALANCE_DUE_DAYS_BEFORE)
