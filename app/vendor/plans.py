"""Module 3, member 1: Vendor Plans & Featured Listings - the vendor's pages.

/vendor/plan                  the plans, prices, current plan and past payments
/vendor/plan/pay              start a bKash payment (POST)
/vendor/plan/callback         bKash sends the vendor back here (?paymentID=...&status=...)
/vendor/plan/receipts/<id>    the confirmation / receipt of one payment
/vendor/analytics             profile views, quote requests and bookings (paid plans)
/vendor/reviews               the reviews couples wrote (Verified Reviews & Ratings)
"""
from flask import abort, flash, redirect, render_template, request, url_for

from .. import constants as c
from ..extensions import db
from ..plan_models import PlanPayment
from ..services import plans
from ..services import reviews as review_service
from ..services.payment_gateway import PROVIDER_LABELS, provider_name
from ..utils import parse_int
from . import bp
from .routes import my_profile


@bp.route("/plan")
def plan():
    profile = my_profile()
    chosen = request.args.get("plan") if request.args.get("plan") in c.PAID_PLANS else None
    return render_template(
        "vendor/plan.html", profile=profile, cards=plans.plan_cards(profile),
        current=plans.current_plan(profile), plan_label=plans.plan_label,
        month_options=c.PLAN_MONTH_OPTIONS, payments=plans.recent_payments(profile),
        warnings={plan: plans.switch_warning(profile, plan) for plan in c.PAID_PLANS},
        provider=provider_name(), provider_labels=PROVIDER_LABELS, chosen=chosen,
        photo_count=len(profile.photos), photo_limit=plans.photo_limit(profile),
    )


@bp.route("/plan/pay", methods=["POST"])
def plan_pay():
    profile = my_profile()
    chosen = request.form.get("plan", "")
    months = parse_int(request.form.get("months"), minimum=1)
    try:
        _payment, url = plans.start_payment(profile, chosen, months)
    except plans.PlanError as exc:
        db.session.rollback()
        flash(exc.message, "danger")
        return redirect(url_for("vendor.plan"))
    return redirect(url)


@bp.route("/plan/callback")
def plan_callback():
    profile = my_profile()
    payment = PlanPayment.query.filter_by(payment_id=request.args.get("paymentID", ""),
                                          vendor_id=profile.id).first()
    if payment is None:
        flash("We could not find that payment.", "danger")
        return redirect(url_for("vendor.plan"))
    try:
        paid, message = plans.finish_payment(payment, request.args.get("status", ""))
    except plans.PlanError as exc:
        flash(exc.message, "warning")
        return redirect(url_for("vendor.plan"))
    if paid:
        flash(message, "success")
        return redirect(url_for("vendor.plan_receipt", payment_id=payment.id))
    flash(message, "warning")
    return redirect(url_for("vendor.plan"))


@bp.route("/plan/receipts/<int:payment_id>")
def plan_receipt(payment_id):
    profile = my_profile()
    payment = db.session.get(PlanPayment, payment_id)
    if payment is None or payment.vendor_id != profile.id:
        abort(404)
    return render_template("vendor/plan_receipt.html", profile=profile, payment=payment,
                           plan_label=plans.plan_label, provider_labels=PROVIDER_LABELS)


@bp.route("/analytics")
def analytics():
    profile = my_profile()
    if not plans.has_analytics(profile):
        return render_template("vendor/analytics.html", profile=profile, locked=True, stats=None)
    return render_template("vendor/analytics.html", profile=profile, locked=False,
                           stats=plans.analytics(profile), plan=plans.plan_label(plans.current_plan(profile)))


@bp.route("/reviews")
def reviews():
    profile = my_profile()
    return render_template("vendor/reviews.html", profile=profile,
                           reviews=review_service.reviews_of_vendor(profile.id),
                           stars=review_service.star_counts(profile.id))
