from flask import abort, current_app, render_template, request, send_from_directory
from flask_login import current_user

from .. import constants as c
from ..extensions import db
from ..models import Ceremony, ServiceCategory, User, VendorProfile, WeddingProject
from ..utils import parse_int
from . import bp


@bp.route("/")
def home():
    categories = ServiceCategory.query.filter_by(active=True).order_by(ServiceCategory.name).all()
    return render_template("main/home.html", categories=categories)


@bp.route("/vendors")
def vendors():
    """Basic list of approved vendors. Module 2 adds the full search, filters and map."""
    category_id = parse_int(request.args.get("category"), minimum=1)
    city = request.args.get("city", "")
    if city not in c.CITIES:
        city = ""

    query = (
        VendorProfile.query.join(User, VendorProfile.user_id == User.id)
        .filter(VendorProfile.status == c.STATUS_APPROVED, User.active.is_(True))
    )
    if category_id:
        query = query.filter(VendorProfile.category_id == category_id)
    if city:
        query = query.filter(VendorProfile.city == city)
    vendor_list = query.order_by(VendorProfile.business_name).all()

    categories = ServiceCategory.query.filter_by(active=True).order_by(ServiceCategory.name).all()
    return render_template(
        "main/vendors.html", vendors=vendor_list, categories=categories,
        category_id=category_id, city=city,
    )


@bp.route("/vendors/<int:vendor_id>")
def vendor_detail(vendor_id):
    vendor = db.get_or_404(VendorProfile, vendor_id)
    is_owner = current_user.is_authenticated and vendor.user_id == current_user.id
    is_admin = current_user.is_authenticated and current_user.is_admin
    visible = vendor.is_approved and vendor.user.active
    # Vendors that are not approved yet are hidden from everyone except themselves and the admin.
    if not visible and not (is_owner or is_admin):
        abort(404)
    return render_template("main/vendor_detail.html", vendor=vendor, is_owner=is_owner, visible=visible)


@bp.route("/schedule/<token>")
def shared_schedule(token):
    """Read-only wedding schedule for family members who have the link."""
    project = WeddingProject.query.filter_by(share_token=token).first_or_404()
    ceremonies = (
        Ceremony.query.filter_by(project_id=project.id)
        .order_by(Ceremony.date, Ceremony.time.is_(None), Ceremony.time, Ceremony.id).all()
    )
    return render_template("main/shared_schedule.html", project=project, ceremonies=ceremonies)


@bp.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], filename, max_age=3600)
