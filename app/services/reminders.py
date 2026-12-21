"""Module 3, member 2: email reminders for checklist deadlines, deposits and the wedding date.

send_due_reminders() looks at today's date and sends what is due. ReminderLog remembers what was
already sent, so running it again the same day sends nothing new. It runs:
  - once a day by itself, on the first page someone opens that day (AUTO_DAILY_REMINDERS),
  - from the command line:  flask send-reminders
  - from the admin's Email outbox page ("Send due reminders now").
"""
import logging
from datetime import timedelta

from flask import current_app, has_request_context, url_for
from sqlalchemy.exc import IntegrityError

from .. import booking_models as b
from ..booking_models import BookingRequest
from ..extensions import db
from ..models import Booking, ChecklistTask, Setting, User, WeddingProject
from ..notify_models import ReminderLog
from ..utils import format_bdt, format_date, today_bd
from .due_dates import deposit_due_date
from .notifications import notify

log = logging.getLogger("ayojon.reminders")

TASK_DAYS_AHEAD = 3                 # remind about a checklist task this many days before it is due
WEDDING_MILESTONES = (30, 7, 1)     # days before the wedding
DEPOSIT_DAYS_AHEAD = 2
LAST_RUN_KEY = "reminders_last_run"


def _days(count):
    return "today" if count == 0 else ("tomorrow" if count == 1 else f"in {count} days")


def due_reminders(today):
    """Every reminder that is due today: [(user, key, title, message, link), ...]."""
    reminders = []

    # Checklist tasks that are not done and are due soon.
    soon = today + timedelta(days=TASK_DAYS_AHEAD)
    tasks = (ChecklistTask.query.join(WeddingProject).join(User, WeddingProject.user_id == User.id)
             .filter(ChecklistTask.is_done.is_(False), ChecklistTask.due_date.isnot(None),
                     ChecklistTask.due_date >= today, ChecklistTask.due_date <= soon, User.active.is_(True))
             .order_by(ChecklistTask.due_date).all())
    for task in tasks:
        left = (task.due_date - today).days
        reminders.append((task.project.owner, f"task:{task.id}:{task.due_date.isoformat()}",
                          "Checklist task due " + _days(left),
                          f'"{task.title}" is due {_days(left)} ({format_date(task.due_date)}).',
                          url_for("couple.checklist")))

    # The wedding date is getting close.
    for days in WEDDING_MILESTONES:
        day = today + timedelta(days=days)
        for project in WeddingProject.query.filter(WeddingProject.wedding_date == day).all():
            if not project.owner.active:
                continue
            open_tasks = sum(1 for task in project.tasks if not task.is_done)
            reminders.append((project.owner, f"wedding:{project.id}:{day.isoformat()}:{days}",
                              f"Your wedding is {_days(days)}",
                              f"{project.title} is on {format_date(day, weekday=True)}. "
                              f"You have {open_tasks} checklist task{'s' if open_tasks != 1 else ''} left.",
                              url_for("couple.dashboard")))

    # Deposits the couple still has to pay.
    rows = (Booking.query.join(BookingRequest, Booking.booking_request_id == BookingRequest.id)
            .filter(Booking.status == "pending_deposit", BookingRequest.status == b.ACCEPTED).all())
    for booking in rows:
        accepted = booking.booking_request.decided_at
        due = deposit_due_date(booking, accepted.date() if accepted else today)
        left = (due - today).days
        if 0 <= left <= DEPOSIT_DAYS_AHEAD and booking.project.owner.active:
            reminders.append((booking.project.owner, f"deposit:{booking.id}:{due.isoformat()}",
                              "Deposit due " + _days(left),
                              f"The {format_bdt(booking.deposit_amount)} deposit for {booking.vendor.business_name} "
                              f"is due {_days(left)} ({format_date(due)}).",
                              url_for("couple.checkout", booking_id=booking.id)))
    return reminders


def _send(today):
    sent = 0
    for user, key, title, message, link in due_reminders(today):
        try:
            with db.session.begin_nested():            # the unique key stops a second copy
                db.session.add(ReminderLog(user_id=user.id, key=key))
        except IntegrityError:
            continue
        notify(user, title, message, link, kind="reminder")
        sent += 1
    db.session.commit()
    return sent


def send_due_reminders(today=None):
    """Send every reminder that is due and not sent yet. Returns how many were sent."""
    today = today or today_bd()
    if has_request_context():
        return _send(today)
    # Outside a web request (command line, background thread) links need the site address.
    with current_app.test_request_context(base_url=current_app.config["SITE_URL"]):
        return _send(today)


def run_daily_job():
    """Background job for the first page of the day."""
    count = send_due_reminders()
    log.info("Daily reminders sent: %s", count)


_checked_day = None      # this process already checked today, so most pages skip the database


def maybe_start_daily_reminders():
    """Start today's reminders once a day (called before each page). Cheap when already done."""
    global _checked_day
    if not current_app.config.get("AUTO_DAILY_REMINDERS"):
        return
    today = today_bd()
    if _checked_day == today:
        return
    _checked_day = today
    row = db.session.get(Setting, LAST_RUN_KEY)
    if row is not None and row.value == today.isoformat():
        return
    if row is None:
        db.session.add(Setting(key=LAST_RUN_KEY, value=today.isoformat()))
    else:
        row.value = today.isoformat()
    from .background import after_commit
    after_commit(run_daily_job)
    try:
        db.session.commit()
    except IntegrityError:                    # another worker started it at the same moment
        db.session.rollback()
