"""Admin pages for Module 3.

/admin/emails          Email outbox: every email the site sent or tried to send (Notifications & Email
                       Reminders), with buttons to send today's reminders now and to retry failed emails
/admin/plan-payments   Vendor plan payments and which vendors are on a paid plan (Vendor Plans)
"""
from flask import flash, redirect, render_template, request, url_for
from sqlalchemy import func

from .. import constants as c
from ..extensions import db
from ..models import VendorProfile
from ..notify_models import EmailLog
from ..plan_models import PAID, PlanPayment
from ..services import mailer, plans
from ..services.reminders import send_due_reminders
from ..utils import log_activity, parse_int, today_bd
from . import bp

PER_PAGE = 50


@bp.route("/emails")
def emails():
    status = request.args.get("status", "")
    query = EmailLog.query
    if status in ("queued", "sent", "failed", "not_sent"):
        query = query.filter_by(status=status)
    total = query.count()
    pages = max((total + PER_PAGE - 1) // PER_PAGE, 1)
    page = min(parse_int(request.args.get("page"), minimum=1) or 1, pages)
    rows = (query.order_by(EmailLog.created_at.desc(), EmailLog.id.desc())
            .offset((page - 1) * PER_PAGE).limit(PER_PAGE).all())
    counts = dict(db.session.query(EmailLog.status, func.count(EmailLog.id)).group_by(EmailLog.status).all())
    return render_template("admin/emails.html", rows=rows, counts=counts, status=status, page=page, pages=pages,
                           configured=mailer.is_configured(), total=total)


@bp.route("/emails/reminders", methods=["POST"])
def send_reminders():
    count = send_due_reminders()
    log_activity("reminders.sent", f"{count} reminder(s)")
    db.session.commit()
    flash(f"{count} reminder{'s' if count != 1 else ''} sent." if count else "No reminders are due right now.",
          "success")
    return redirect(url_for("admin.emails"))


@bp.route("/emails/retry", methods=["POST"])
def retry_emails():
    if not mailer.is_configured():
        flash("Email is not set up. Add MAIL_USERNAME and MAIL_PASSWORD to .env first.", "danger")
        return redirect(url_for("admin.emails"))
    count = mailer.retry_failed()
    db.session.commit()
    flash(f"Trying {count} failed email{'s' if count != 1 else ''} again.", "success")
    return redirect(url_for("admin.emails"))


@bp.route("/plan-payments")
def plan_payments():
    today = today_bd()
    payments = PlanPayment.query.order_by(PlanPayment.created_at.desc(), PlanPayment.id.desc()).limit(100).all()
    paid_total = db.session.query(func.coalesce(func.sum(PlanPayment.amount), 0)).filter_by(status=PAID).scalar()
    on_paid_plan = (VendorProfile.query.filter(VendorProfile.plan.in_(c.PAID_PLANS),
                                               VendorProfile.plan_expires_on >= today)
                    .order_by(VendorProfile.plan_expires_on).all())
    return render_template("admin/plan_payments.html", payments=payments, paid_total=paid_total,
                           on_paid_plan=on_paid_plan, plan_label=plans.plan_label,
                           prices={plan: plans.monthly_price(plan) for plan in c.PAID_PLANS})
