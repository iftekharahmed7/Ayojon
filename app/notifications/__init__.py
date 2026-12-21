"""Module 3, member 2: Notifications & Email Reminders - the notifications page (every role).

/notifications              the list, newest first, with the email on/off switch
/notifications/<id>/open    mark one as read and go to the page it is about
/notifications/read-all     mark everything as read
/notifications/email        turn email notifications on or off
"""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Notification
from ..utils import is_safe_next, parse_int

bp = Blueprint("notifications", __name__, url_prefix="/notifications")

PER_PAGE = 30


@bp.before_app_request
def daily_reminders():
    """Start today's email reminders on the first page of the day (see app/services/reminders.py)."""
    if request.endpoint == "static":
        return
    from ..services.reminders import maybe_start_daily_reminders
    maybe_start_daily_reminders()


@bp.app_context_processor
def unread_notifications():
    """The number on the bell in the nav bar."""
    if not current_user.is_authenticated:
        return {"unread_notifications": 0}
    return {"unread_notifications": Notification.query.filter_by(user_id=current_user.id, is_read=False).count()}


def _mine():
    return Notification.query.filter_by(user_id=current_user.id)


@bp.route("")
@login_required
def index():
    total = _mine().count()
    pages = max((total + PER_PAGE - 1) // PER_PAGE, 1)
    page = min(parse_int(request.args.get("page"), minimum=1) or 1, pages)
    rows = (_mine().order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset((page - 1) * PER_PAGE).limit(PER_PAGE).all())
    return render_template("notifications/index.html", rows=rows, page=page, pages=pages, total=total)


@bp.route("/<int:notification_id>/open", methods=["POST"])
@login_required
def open_one(notification_id):
    row = db.session.get(Notification, notification_id)
    if row is None or row.user_id != current_user.id:
        abort(404)
    row.is_read = True
    db.session.commit()
    # Only follow links to pages on this site.
    if row.link and is_safe_next(row.link):
        return redirect(row.link)
    return redirect(url_for("notifications.index"))


@bp.route("/read-all", methods=["POST"])
@login_required
def read_all():
    _mine().filter_by(is_read=False).update({"is_read": True})
    db.session.commit()
    flash("All notifications are marked as read.", "success")
    return redirect(url_for("notifications.index"))


@bp.route("/email", methods=["POST"])
@login_required
def email_setting():
    current_user.email_notifications = request.form.get("email_notifications") == "1"
    db.session.commit()
    flash("Email notifications are on." if current_user.email_notifications
          else "Email notifications are off. Payment receipts are still emailed.", "success")
    return redirect(url_for("notifications.index"))
