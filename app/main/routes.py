from flask import abort, current_app, render_template, send_from_directory
from flask_login import current_user

from ..extensions import db
from ..models import Ceremony, ServiceCategory, VendorProfile, WeddingProject
from ..services import demo_photos, plans
from ..services import reviews as review_service
from . import bp
from .search import date_to_check, map_pins, my_wedding_ids, search_page


@bp.app_context_processor
def photo_helpers():
    return {"page_banner": demo_photos.page_banner, "stage_photo": demo_photos.stage_photo}


@bp.route("/")
def home():
    categories = ServiceCategory.query.filter_by(active=True).order_by(ServiceCategory.name).all()
    return render_template("main/home.html", categories=categories, photos=demo_photos.site_photos(),
                           stages=demo_photos.WEDDING_STAGES, own_pictures=demo_photos.CATEGORY_PICTURES)


@bp.route("/about")
def about():
    """Our story: why we made Ayojon and who made it."""
    return render_template("main/about.html")


@bp.route("/vendors")
def vendors():
    """Module 2, feature 1: vendor search with filters and a map (see search.py)."""
    return render_template("main/vendors.html", **search_page())


@bp.route("/vendors/<int:vendor_id>")
def vendor_detail(vendor_id):
    vendor = db.get_or_404(VendorProfile, vendor_id)
    is_owner = current_user.is_authenticated and vendor.user_id == current_user.id
    is_admin = current_user.is_authenticated and current_user.is_admin
    visible = vendor.is_approved and vendor.user.active
    # Vendors that are not approved yet are hidden from everyone except themselves and the admin.
    if not visible and not (is_owner or is_admin):
        abort(404)
    day, date_error = date_to_check()
    if visible and not (is_owner or is_admin):
        plans.record_view(vendor)          # Module 3 vendor plans: analytics
    return render_template(
        "main/vendor_detail.html", vendor=vendor, is_owner=is_owner, visible=visible,
        day=day, date_error=date_error, in_my_wedding=vendor.id in my_wedding_ids(),
        pins=map_pins([vendor], day),
        # Module 3, Verified Reviews & Ratings
        reviews=review_service.reviews_of_vendor(vendor.id), stars=review_service.star_counts(vendor.id),
        featured=plans.is_featured(vendor),
    )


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
