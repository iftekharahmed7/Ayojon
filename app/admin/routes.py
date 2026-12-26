from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from flask import abort, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_user
from sqlalchemy import func

from .. import constants as c
from ..auth.routes import check_login
from ..extensions import db
from ..models import (ActivityLog, CeremonyTemplate, ChecklistTemplate, ServiceCategory, User,
                      VendorProfile, WeddingProject, Booking, CommissionLedger,
                      PaymentTransaction, utcnow)
from ..services.notification_events import vendor_decision
from ..utils import (clean, clean_multiline, get_setting, is_valid_email, log_activity, parse_int,
                     parse_time, set_setting)
from . import bp


# ---------------------------------------------------------------------------
# Admin login (separate from the public login page)
# ---------------------------------------------------------------------------
@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated and current_user.is_admin:
        return redirect(url_for("admin.dashboard"))
    email, error = "", None
    if request.method == "POST":
        email = clean(request.form.get("email"), 255).lower()
        user, error = check_login(email, request.form.get("password") or "", admin_only=True)
        if user is not None:
            session.clear()
            login_user(user)
            log_activity("admin.login", user.email, user=user)
            db.session.commit()
            return redirect(url_for("admin.dashboard"))
    return render_template("admin/login.html", email=email, error=error)


# ---------------------------------------------------------------------------
# Dashboard and activity
# ---------------------------------------------------------------------------
@bp.route("/")
def dashboard():
    role_counts = dict(db.session.query(User.role, func.count(User.id)).group_by(User.role).all())
    status_counts = dict(
        db.session.query(VendorProfile.status, func.count(VendorProfile.id))
        .group_by(VendorProfile.status).all()
    )
    stats = {
        "couples": role_counts.get(c.ROLE_COUPLE, 0),
        "vendor_accounts": role_counts.get(c.ROLE_VENDOR, 0),
        "pending": status_counts.get(c.STATUS_PENDING, 0),
        "approved": status_counts.get(c.STATUS_APPROVED, 0),
        "rejected": status_counts.get(c.STATUS_REJECTED, 0),
        "projects": WeddingProject.query.count(),
    }
    recent = ActivityLog.query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(10).all()
    pending = (VendorProfile.query.filter_by(status=c.STATUS_PENDING)
               .order_by(VendorProfile.submitted_at).limit(5).all())
    return render_template("admin/dashboard.html", stats=stats, recent=recent, pending=pending)


@bp.route("/activity")
def activity():
    page = parse_int(request.args.get("page"), minimum=1) or 1
    logs = (ActivityLog.query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
            .paginate(page=page, per_page=50, error_out=False))
    return render_template("admin/activity.html", logs=logs)


# ---------------------------------------------------------------------------
# Vendor applications
# ---------------------------------------------------------------------------
@bp.route("/vendors")
def vendors():
    status = request.args.get("status", c.STATUS_PENDING)
    if status not in (c.STATUS_PENDING, c.STATUS_APPROVED, c.STATUS_REJECTED):
        status = c.STATUS_PENDING
    vendor_list = (VendorProfile.query.filter_by(status=status)
                   .order_by(VendorProfile.submitted_at.desc()).all())
    return render_template("admin/vendors.html", vendors=vendor_list, status=status)


@bp.route("/vendors/<int:vendor_id>")
def vendor_detail(vendor_id):
    vendor = db.get_or_404(VendorProfile, vendor_id)
    return render_template("admin/vendor_detail.html", vendor=vendor)


@bp.route("/vendors/<int:vendor_id>/approve", methods=["POST"])
def vendor_approve(vendor_id):
    vendor = db.get_or_404(VendorProfile, vendor_id)
    if vendor.status != c.STATUS_PENDING:
        flash("Only pending applications can be approved.", "danger")
        return redirect(url_for("admin.vendor_detail", vendor_id=vendor.id))
    vendor.status = c.STATUS_APPROVED
    vendor.rejection_reason = None
    vendor.reviewed_at = utcnow()
    vendor.reviewed_by = current_user
    log_activity("vendor.approved", vendor.business_name)
    vendor_decision(vendor)                 # Module 3: in-app notification and email
    db.session.commit()
    flash(f"{vendor.business_name} approved. It now appears in the vendor list.", "success")
    return redirect(url_for("admin.vendors"))


@bp.route("/vendors/<int:vendor_id>/reject", methods=["POST"])
def vendor_reject(vendor_id):
    """Reject a pending application, or take approval away from an approved vendor."""
    vendor = db.get_or_404(VendorProfile, vendor_id)
    if vendor.status not in (c.STATUS_PENDING, c.STATUS_APPROVED):
        flash("This application cannot be rejected in its current state.", "danger")
        return redirect(url_for("admin.vendor_detail", vendor_id=vendor.id))
    reason = clean_multiline(request.form.get("reason"), 500)
    if len(reason) < 5:
        flash("Write a short reason so the vendor knows what to fix.", "danger")
        return redirect(url_for("admin.vendor_detail", vendor_id=vendor.id))
    was_approved = vendor.status == c.STATUS_APPROVED
    vendor.status = c.STATUS_REJECTED
    vendor.rejection_reason = reason
    vendor.reviewed_at = utcnow()
    vendor.reviewed_by = current_user
    log_activity("vendor.approval_removed" if was_approved else "vendor.rejected", vendor.business_name)
    vendor_decision(vendor)                 # Module 3: in-app notification and email
    db.session.commit()
    flash(f"{vendor.business_name} rejected. The vendor can see your reason and apply again.", "success")
    return redirect(url_for("admin.vendors"))


# ---------------------------------------------------------------------------
# Service categories
# ---------------------------------------------------------------------------
def _category_name_error(name, ignore_id=None):
    if len(name) < 2:
        return "Enter a category name."
    clash = ServiceCategory.query.filter(func.lower(ServiceCategory.name) == name.lower()).first()
    if clash is not None and clash.id != ignore_id:
        return f"A category called '{clash.name}' already exists."
    return None


@bp.route("/categories")
def categories():
    rows = (
        db.session.query(ServiceCategory, func.count(VendorProfile.id))
        .outerjoin(VendorProfile, VendorProfile.category_id == ServiceCategory.id)
        .group_by(ServiceCategory.id).order_by(ServiceCategory.name).all()
    )
    return render_template("admin/categories.html", rows=rows)


@bp.route("/categories/add", methods=["POST"])
def category_add():
    name = clean(request.form.get("name"), 80)
    error = _category_name_error(name)
    if error:
        flash(error, "danger")
    else:
        db.session.add(ServiceCategory(name=name))
        log_activity("category.added", name)
        db.session.commit()
        flash(f"Category '{name}' added.", "success")
    return redirect(url_for("admin.categories"))


@bp.route("/categories/<int:category_id>/rename", methods=["POST"])
def category_rename(category_id):
    category = db.get_or_404(ServiceCategory, category_id)
    name = clean(request.form.get("name"), 80)
    error = _category_name_error(name, ignore_id=category.id)
    if error:
        flash(error, "danger")
    else:
        log_activity("category.renamed", f"{category.name} -> {name}")
        category.name = name
        db.session.commit()
        flash("Category renamed.", "success")
    return redirect(url_for("admin.categories"))


@bp.route("/categories/<int:category_id>/toggle", methods=["POST"])
def category_toggle(category_id):
    """Switch a category on or off. Off = hidden from new vendor sign-ups and the vendor list filter."""
    category = db.get_or_404(ServiceCategory, category_id)
    category.active = not category.active
    log_activity("category.switched_on" if category.active else "category.switched_off", category.name)
    db.session.commit()
    flash(f"'{category.name}' is now {'on' if category.active else 'off'}.", "success")
    return redirect(url_for("admin.categories"))


# ---------------------------------------------------------------------------
# Common templates: checklist tasks and wedding functions
# ---------------------------------------------------------------------------
@bp.route("/templates")
def templates():
    checklist_templates = (ChecklistTemplate.query
                           .order_by(ChecklistTemplate.days_before.desc(), ChecklistTemplate.id).all())
    ceremony_templates = (CeremonyTemplate.query
                          .order_by(CeremonyTemplate.offset_days, CeremonyTemplate.id).all())
    return render_template("admin/templates.html", checklist_templates=checklist_templates,
                           ceremony_templates=ceremony_templates)


def _read_checklist_template(errors):
    title = clean(request.form.get("title"), 200)
    days_before = parse_int(request.form.get("days_before"), minimum=0, maximum=730)
    tradition = request.form.get("tradition", "")
    if len(title) < 3:
        errors["title"] = "Enter the task."
    if days_before is None:
        errors["days_before"] = "Enter a number of days from 0 to 730."
    if tradition and tradition not in c.TRADITION_LABELS:
        errors["tradition"] = "Choose a tradition from the list."
    return title, days_before, tradition or None, bool(request.form.get("active"))


@bp.route("/templates/checklist/new", methods=["GET", "POST"])
def checklist_template_new():
    errors, form = {}, {"active": "1"}
    if request.method == "POST":
        title, days_before, tradition, active = _read_checklist_template(errors)
        form = dict(request.form)
        if not errors:
            db.session.add(ChecklistTemplate(title=title, days_before=days_before,
                                             tradition=tradition, active=active))
            log_activity("template.checklist_added", title)
            db.session.commit()
            flash("Checklist task template added. New wedding projects will get it.", "success")
            return redirect(url_for("admin.templates"))
    return render_template("admin/checklist_template_form.html", template=None, form=form, errors=errors)


@bp.route("/templates/checklist/<int:template_id>/edit", methods=["GET", "POST"])
def checklist_template_edit(template_id):
    template = db.get_or_404(ChecklistTemplate, template_id)
    errors = {}
    form = {"title": template.title, "days_before": str(template.days_before),
            "tradition": template.tradition or "", "active": "1" if template.active else ""}
    if request.method == "POST":
        title, days_before, tradition, active = _read_checklist_template(errors)
        form = dict(request.form)
        if not errors:
            template.title, template.days_before = title, days_before
            template.tradition, template.active = tradition, active
            log_activity("template.checklist_updated", title)
            db.session.commit()
            flash("Checklist task template updated.", "success")
            return redirect(url_for("admin.templates"))
    return render_template("admin/checklist_template_form.html", template=template, form=form,
                           errors=errors)


@bp.route("/templates/checklist/<int:template_id>/delete", methods=["POST"])
def checklist_template_delete(template_id):
    template = db.get_or_404(ChecklistTemplate, template_id)
    log_activity("template.checklist_deleted", template.title)
    db.session.delete(template)
    db.session.commit()
    flash("Checklist task template deleted. Existing wedding projects keep their tasks.", "success")
    return redirect(url_for("admin.templates"))


def _read_ceremony_template(errors):
    name = clean(request.form.get("name"), 120)
    description = clean(request.form.get("description"), 255)
    offset_days = parse_int(request.form.get("offset_days"), minimum=-365, maximum=365)
    raw_time = (request.form.get("default_time") or "").strip()
    default_time = parse_time(raw_time)
    if len(name) < 2:
        errors["name"] = "Enter the name of the function."
    if offset_days is None:
        errors["offset_days"] = "Enter a whole number from -365 to 365."
    if raw_time and default_time is None:
        errors["default_time"] = "Enter a valid time or leave it empty."
    return (name, description, offset_days, default_time,
            bool(request.form.get("is_core")), bool(request.form.get("active")))


@bp.route("/templates/ceremony/new", methods=["GET", "POST"])
def ceremony_template_new():
    errors, form = {}, {"active": "1", "offset_days": "0"}
    if request.method == "POST":
        name, description, offset_days, default_time, is_core, active = _read_ceremony_template(errors)
        form = dict(request.form)
        if not errors:
            db.session.add(CeremonyTemplate(name=name, description=description, offset_days=offset_days,
                                            default_time=default_time, is_core=is_core, active=active))
            log_activity("template.ceremony_added", name)
            db.session.commit()
            flash("Function template added.", "success")
            return redirect(url_for("admin.templates"))
    return render_template("admin/ceremony_template_form.html", template=None, form=form, errors=errors)


@bp.route("/templates/ceremony/<int:template_id>/edit", methods=["GET", "POST"])
def ceremony_template_edit(template_id):
    template = db.get_or_404(CeremonyTemplate, template_id)
    errors = {}
    form = {
        "name": template.name, "description": template.description,
        "offset_days": str(template.offset_days),
        "default_time": template.default_time.strftime("%H:%M") if template.default_time else "",
        "is_core": "1" if template.is_core else "", "active": "1" if template.active else "",
    }
    if request.method == "POST":
        name, description, offset_days, default_time, is_core, active = _read_ceremony_template(errors)
        form = dict(request.form)
        if not errors:
            template.name, template.description, template.offset_days = name, description, offset_days
            template.default_time, template.is_core, template.active = default_time, is_core, active
            log_activity("template.ceremony_updated", name)
            db.session.commit()
            flash("Function template updated.", "success")
            return redirect(url_for("admin.templates"))
    return render_template("admin/ceremony_template_form.html", template=template, form=form,
                           errors=errors)


@bp.route("/templates/ceremony/<int:template_id>/delete", methods=["POST"])
def ceremony_template_delete(template_id):
    template = db.get_or_404(CeremonyTemplate, template_id)
    log_activity("template.ceremony_deleted", template.name)
    db.session.delete(template)
    db.session.commit()
    flash("Function template deleted. Timelines that already use it are not changed.", "success")
    return redirect(url_for("admin.templates"))


# ---------------------------------------------------------------------------
# Platform settings: commission rate, vendor plan prices, support email
# ---------------------------------------------------------------------------
def _decimal_in_range(text, low, high):
    try:
        number = Decimal((text or "").replace(",", "").strip())
    except InvalidOperation:
        return None
    if not number.is_finite() or number < low or number > high:
        return None
    return number


@bp.route("/settings", methods=["GET", "POST"])
def settings():
    errors = {}
    form = {key: get_setting(key) for key in c.SETTING_DEFAULTS}
    if request.method == "POST":
        form = {key: (request.form.get(key) or "").strip() for key in c.SETTING_DEFAULTS}
        rate = _decimal_in_range(form["commission_rate"], 0, 50)
        standard = _decimal_in_range(form["plan_price_standard"], 0, 1000000)
        premium = _decimal_in_range(form["plan_price_premium"], 0, 1000000)
        if rate is None:
            errors["commission_rate"] = "Enter a rate from 0 to 50."
        if standard is None:
            errors["plan_price_standard"] = "Enter a price from 0 to 10,00,000."
        if premium is None:
            errors["plan_price_premium"] = "Enter a price from 0 to 10,00,000."
        if not is_valid_email(form["support_email"]):
            errors["support_email"] = "Enter a valid email address."
        if not errors:
            set_setting("commission_rate", f"{rate.normalize():f}")
            set_setting("plan_price_standard", f"{standard.normalize():f}")
            set_setting("plan_price_premium", f"{premium.normalize():f}")
            set_setting("support_email", form["support_email"].lower())
            log_activity("settings.updated", f"commission {rate}%, standard {standard}, premium {premium}")
            db.session.commit()
            flash("Platform settings saved.", "success")
            return redirect(url_for("admin.settings"))
    return render_template("admin/settings.html", form=form, errors=errors, labels=c.SETTING_DEFAULTS)


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
@bp.route("/users")
def users():
    role = request.args.get("role", "")
    query = User.query
    if role in (c.ROLE_COUPLE, c.ROLE_VENDOR, c.ROLE_ADMIN):
        query = query.filter_by(role=role)
    else:
        role = ""
    return render_template("admin/users.html", users=query.order_by(User.created_at.desc()).all(), role=role)


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
def user_toggle(user_id):
    """Deactivate or reactivate a couple or vendor account. Deactivated accounts cannot log in."""
    user = db.get_or_404(User, user_id)
    if user.is_admin:
        abort(403)  # admin accounts are managed from the command line, not from this page
    user.active = not user.active
    log_activity("user.reactivated" if user.active else "user.deactivated", user.email)
    db.session.commit()
    flash(f"{user.email} is now {'active' if user.active else 'deactivated'}.", "success")
    return redirect(url_for("admin.users", role=request.form.get("role") or None))


# ---------------------------------------------------------------------------
# Platform commission ledger (read-only)
# ---------------------------------------------------------------------------

@bp.route("/commission-ledger")
def commission_ledger():
    """Read-only admin view of successful payments and commission records."""
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()
    vendor_id = request.args.get("vendor_id", "").strip()
    category_id = request.args.get("category_id", "").strip()

    commission_query = CommissionLedger.query
    payment_query = PaymentTransaction.query.join(
        Booking, PaymentTransaction.booking_id == Booking.id
    )

    def apply_filters(query, date_column):
        nonlocal start_date, end_date, vendor_id, category_id

        if start_date:
            try:
                start = datetime.strptime(start_date, "%Y-%m-%d").date()
                query = query.filter(
                    date_column >= datetime.combine(start, time.min)
                )
            except ValueError:
                start_date = ""

        if end_date:
            try:
                end = datetime.strptime(end_date, "%Y-%m-%d").date()
                query = query.filter(
                    date_column < datetime.combine(
                        end + timedelta(days=1), time.min
                    )
                )
            except ValueError:
                end_date = ""

        if vendor_id:
            try:
                query = query.filter(Booking.vendor_id == int(vendor_id))
            except ValueError:
                vendor_id = ""

        if category_id:
            try:
                query = query.filter(Booking.category_id == int(category_id))
            except ValueError:
                category_id = ""

        return query

    commission_query = apply_filters(
        commission_query, CommissionLedger.created_at
    )

    payment_query = apply_filters(
        payment_query, PaymentTransaction.created_at
    ).filter(PaymentTransaction.status == "success")

    commission_rows = commission_query.order_by(
        CommissionLedger.created_at.desc()
    ).all()

    payment_rows = payment_query.order_by(
        PaymentTransaction.created_at.desc()
    ).all()

    total_commission = sum(
        (row.commission_amount for row in commission_rows), Decimal("0")
    )
    total_gross = sum(
        (row.gross_amount for row in commission_rows), Decimal("0")
    )
    total_payments = sum(
        (row.amount for row in payment_rows), Decimal("0")
    )

    return render_template(
        "admin/commission_ledger.html",
        rows=commission_rows,
        payment_rows=payment_rows,
        total_commission=total_commission,
        total_gross=total_gross,
        total_payments=total_payments,
        vendors=VendorProfile.query.order_by(
            VendorProfile.business_name
        ).all(),
        categories=ServiceCategory.query.order_by(
            ServiceCategory.name
        ).all(),
        start_date=start_date,
        end_date=end_date,
        vendor_id=vendor_id,
        category_id=category_id,
    )
