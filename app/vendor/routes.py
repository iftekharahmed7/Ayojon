import re

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import constants as c
from ..extensions import db
from ..models import (AddOn, Package, PackageInclusion, PortfolioPhoto, ServiceCategory, VendorBookedDate,
                      VendorProfile, utcnow)
from ..services.bookings import holding_booking
from ..services.plans import current_plan, photo_limit, plan_label

from ..services.uploads import delete_photo_file, save_photo
from ..utils import (clean, clean_multiline, format_date, is_valid_email, log_activity, normalise_phone,
                     parse_date, parse_int, parse_money, today_bd)
from . import bp

LICENSE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 /\-]{2,59}$")
MAX_INCLUSIONS = 30
# A map pin has to be inside Bangladesh: (lowest, highest) latitude and longitude.
LATITUDES = (20.5, 26.7)
LONGITUDES = (88.0, 92.7)


def active_categories():
    return ServiceCategory.query.filter_by(active=True).order_by(ServiceCategory.name).all()


def as_options(categories):
    """[(id, name), ...] for the category dropdown."""
    return [(category.id, category.name) for category in categories]


def my_profile():
    return current_user.vendor_profile


def read_business_fields(errors, form=None):
    """Business name, category, city and contact phone.

    `form` is the submitted values: the web form by default, or the JSON body from the API."""
    form = request.form if form is None else form
    data = {
        "business_name": clean(form.get("business_name"), 150),
        "category_id": parse_int(form.get("category_id"), minimum=1),
        "city": form.get("city", ""),
        "contact_phone": normalise_phone(form.get("contact_phone")),
    }
    if len(data["business_name"]) < 2:
        errors["business_name"] = "Enter your business name."
    category = db.session.get(ServiceCategory, data["category_id"]) if data["category_id"] else None
    if category is None or not category.active:
        errors["category_id"] = "Choose a service category."
    if data["city"] not in c.CITIES:
        errors["city"] = "Choose your city."
    if data["contact_phone"] is None:
        errors["contact_phone"] = "Enter a valid phone number, for example 01712345678."
    return data


def read_profile_form(errors, form=None):
    """Everything on the edit-profile form: the business fields plus email and description."""
    form = request.form if form is None else form
    data = read_business_fields(errors, form)
    contact_email = clean(form.get("contact_email"), 255).lower()
    if contact_email and not is_valid_email(contact_email):
        errors["contact_email"] = "Enter a valid email address or leave it empty."
    data["contact_email"] = contact_email or None
    data["description"] = clean_multiline(form.get("description"), 2000)
    return data


def read_location(errors):
    """The pin from the map on the edit-profile form. Returns (latitude, longitude), or (None, None) for no pin."""
    raw = [request.form.get(name, "").strip() for name in ("latitude", "longitude")]
    if not any(raw):
        return None, None
    try:
        latitude, longitude = (round(float(value), 6) for value in raw)
    except ValueError:
        latitude = longitude = None
    if (latitude is None or not LATITUDES[0] <= latitude <= LATITUDES[1]
            or not LONGITUDES[0] <= longitude <= LONGITUDES[1]):
        errors["location"] = "Click the map to put your pin inside Bangladesh, or remove the pin."
        return None, None
    return latitude, longitude


# ---------------------------------------------------------------------------
# Application for verification (steps 2 and 3 of vendor registration)
# ---------------------------------------------------------------------------
@bp.route("/")
def home():
    profile = my_profile()
    if profile is None or profile.status == c.STATUS_DRAFT:
        return redirect(url_for("vendor.apply_business"))
    if profile.status == c.STATUS_APPROVED:
        return redirect(url_for("vendor.dashboard"))
    return render_template("vendor/status.html", profile=profile)


def _can_apply(profile):
    return profile is None or profile.status in (c.STATUS_DRAFT, c.STATUS_REJECTED)


@bp.route("/apply/business", methods=["GET", "POST"])
def apply_business():
    """Step 2 of 3: business details."""
    profile = my_profile()
    if not _can_apply(profile):
        return redirect(url_for("vendor.home"))

    errors = {}
    if request.method == "POST":
        data = read_business_fields(errors)
        form = dict(request.form)
        if not errors:
            if profile is None:
                profile = VendorProfile(user=current_user, status=c.STATUS_DRAFT, **data)
                db.session.add(profile)
            else:
                for key, value in data.items():
                    setattr(profile, key, value)
            db.session.commit()
            return redirect(url_for("vendor.apply_verify"))
    elif profile is not None:
        form = {"business_name": profile.business_name, "category_id": str(profile.category_id),
                "city": profile.city, "contact_phone": profile.contact_phone}
    else:
        form = {"contact_phone": current_user.phone}

    return render_template("vendor/apply_business.html", form=form, errors=errors,
                           category_options=as_options(active_categories()))


@bp.route("/apply/verify", methods=["GET", "POST"])
def apply_verify():
    """Step 3 of 3: licence number, review and submit."""
    profile = my_profile()
    if profile is None:
        return redirect(url_for("vendor.apply_business"))
    if not _can_apply(profile):
        return redirect(url_for("vendor.home"))

    errors = {}
    form = {"license_number": profile.license_number or ""}
    if request.method == "POST":
        license_number = clean(request.form.get("license_number"), 60)
        form = {"license_number": license_number}
        if not LICENSE_RE.match(license_number):
            errors["license_number"] = ("Enter your trade licence or business registration number "
                                        "(letters, numbers, spaces, / and - only).")
        if not request.form.get("confirm"):
            errors["confirm"] = "Please confirm that these details are correct."
        if not errors:
            profile.license_number = license_number
            profile.status = c.STATUS_PENDING
            profile.submitted_at = utcnow()
            profile.rejection_reason = None
            log_activity("vendor.submitted", profile.business_name)
            db.session.commit()
            flash("Application submitted. An admin will review it soon.", "success")
            return redirect(url_for("vendor.home"))

    return render_template("vendor/apply_verify.html", profile=profile, form=form, errors=errors)


# ---------------------------------------------------------------------------
# Dashboard and business profile
# ---------------------------------------------------------------------------
@bp.route("/dashboard")
def dashboard():
    profile = my_profile()
    today = today_bd()
    return render_template("vendor/dashboard.html", profile=profile, today=today,
                           booked_dates=[row for row in profile.booked_dates if row.date >= today],
                           max_photos=photo_limit(profile),
                           plan=current_plan(profile), plan_label=plan_label)


@bp.route("/profile/edit", methods=["GET", "POST"])
def profile_edit():
    profile = my_profile()
    errors = {}
    if request.method == "POST":
        data = read_profile_form(errors)
        data["latitude"], data["longitude"] = read_location(errors)
        form = dict(request.form)
        if not errors:
            for key, value in data.items():
                setattr(profile, key, value)
            db.session.commit()
            flash("Business profile updated.", "success")
            return redirect(url_for("vendor.dashboard"))
    else:
        form = {"business_name": profile.business_name, "category_id": str(profile.category_id),
                "city": profile.city, "contact_phone": profile.contact_phone,
                "contact_email": profile.contact_email or "", "description": profile.description,
                "latitude": profile.latitude if profile.is_on_map else "",
                "longitude": profile.longitude if profile.is_on_map else ""}

    # Keep the vendor's current category in the list even if the admin has switched it off.
    categories = active_categories()
    if profile.category not in categories:
        categories.append(profile.category)
    return render_template("vendor/profile_form.html", profile=profile, form=form, errors=errors,
                           category_options=as_options(categories))


@bp.route("/profile/delete", methods=["POST"])
def profile_delete():
    """Remove the business listing with its packages, add-ons and photos.
    The login account stays, so the vendor can apply again later."""
    profile = my_profile()
    for photo in profile.photos:
        delete_photo_file(photo.filename)
    log_activity("vendor.profile_deleted", profile.business_name)
    db.session.delete(profile)
    db.session.commit()
    flash("Your business profile, packages, add-ons and photos were deleted.", "success")
    return redirect(url_for("vendor.home"))


# ---------------------------------------------------------------------------
# Packages
# ---------------------------------------------------------------------------
def _my_package_or_404(package_id):
    package = db.session.get(Package, package_id)
    if package is None or package.vendor_id != my_profile().id:
        abort(404)  # also hides other vendors' packages
    return package


def read_package_form(errors, form=None):
    form = request.form if form is None else form
    name = clean(form.get("name"), 120)
    price = parse_money(form.get("price"))
    description = clean(form.get("description"), 500)
    lines = [clean(line, 200) for line in (form.get("inclusions") or "").splitlines()]
    inclusions = [line for line in lines if line]

    if len(name) < 2:
        errors["name"] = "Enter a package name."
    if price is None:
        errors["price"] = "Enter the price in taka, for example 85000."
    if not inclusions:
        errors["inclusions"] = "List at least one thing that is included (one per line)."
    elif len(inclusions) > MAX_INCLUSIONS:
        errors["inclusions"] = f"List at most {MAX_INCLUSIONS} inclusions."
    return name, price, description, inclusions


def _lines(name):
    """A text box with one item per line -> tidy text, without empty lines."""
    lines = [clean(line, 200) for line in (request.form.get(name) or "").splitlines()]
    return "\n".join([line for line in lines if line][:MAX_INCLUSIONS])


def read_package_details():
    """The optional parts of the package form: price per guest, what is not included, extra charges."""
    return {
        "price_per_guest": request.form.get("price_per_guest") == "1",
        "exclusions": _lines("exclusions"),
        "extra_charges": _lines("extra_charges"),
    }


def _package_form_page(package, errors, form=None):
    if form is None and package is not None:
        form = {"name": package.name, "price": f"{package.price:.0f}",
                "price_per_guest": "1" if package.price_per_guest else "",
                "description": package.description,
                "inclusions": "\n".join(i.text for i in package.inclusions),
                "exclusions": package.exclusions, "extra_charges": package.extra_charges}
    return render_template("vendor/package_form.html", package=package, form=form or {}, errors=errors)


@bp.route("/packages/new", methods=["GET", "POST"])
def package_new():
    errors = {}
    if request.method == "POST":
        name, price, description, inclusions = read_package_form(errors)
        if not errors:
            package = Package(vendor=my_profile(), name=name, price=price, description=description,
                              **read_package_details())
            package.inclusions = [PackageInclusion(text=text, position=i)
                                  for i, text in enumerate(inclusions)]
            db.session.add(package)
            db.session.commit()
            flash(f"Package '{name}' added.", "success")
            return redirect(url_for("vendor.dashboard"))
        return _package_form_page(None, errors, form=dict(request.form))
    return _package_form_page(None, errors)


@bp.route("/packages/<int:package_id>/edit", methods=["GET", "POST"])
def package_edit(package_id):
    package = _my_package_or_404(package_id)
    errors = {}
    if request.method == "POST":
        name, price, description, inclusions = read_package_form(errors)
        if not errors:
            package.name, package.price, package.description = name, price, description
            for key, value in read_package_details().items():
                setattr(package, key, value)
            package.inclusions = [PackageInclusion(text=text, position=i)
                                  for i, text in enumerate(inclusions)]
            db.session.commit()
            flash(f"Package '{name}' updated.", "success")
            return redirect(url_for("vendor.dashboard"))
        return _package_form_page(package, errors, form=dict(request.form))
    return _package_form_page(package, errors)


@bp.route("/packages/<int:package_id>/delete", methods=["POST"])
def package_delete(package_id):
    package = _my_package_or_404(package_id)
    name = package.name
    db.session.delete(package)
    db.session.commit()
    flash(f"Package '{name}' deleted.", "success")
    return redirect(url_for("vendor.dashboard"))


# ---------------------------------------------------------------------------
# Add-ons (optional services)
# ---------------------------------------------------------------------------
def _my_addon_or_404(addon_id):
    addon = db.session.get(AddOn, addon_id)
    if addon is None or addon.vendor_id != my_profile().id:
        abort(404)
    return addon


def read_addon_form(errors, form=None):
    form = request.form if form is None else form
    name = clean(form.get("name"), 120)
    price = parse_money(form.get("price"))
    description = clean(form.get("description"), 255)
    if len(name) < 2:
        errors["name"] = "Enter a name for the optional service."
    if price is None:
        errors["price"] = "Enter the price in taka, for example 5000."
    return name, price, description


@bp.route("/addons/new", methods=["GET", "POST"])
def addon_new():
    errors, form = {}, {}
    if request.method == "POST":
        name, price, description = read_addon_form(errors)
        form = dict(request.form)
        if not errors:
            db.session.add(AddOn(vendor=my_profile(), name=name, price=price, description=description))
            db.session.commit()
            flash(f"Optional service '{name}' added.", "success")
            return redirect(url_for("vendor.dashboard"))
    return render_template("vendor/addon_form.html", addon=None, form=form, errors=errors)


@bp.route("/addons/<int:addon_id>/edit", methods=["GET", "POST"])
def addon_edit(addon_id):
    addon = _my_addon_or_404(addon_id)
    errors = {}
    form = {"name": addon.name, "price": f"{addon.price:.0f}", "description": addon.description}
    if request.method == "POST":
        name, price, description = read_addon_form(errors)
        form = dict(request.form)
        if not errors:
            addon.name, addon.price, addon.description = name, price, description
            db.session.commit()
            flash(f"Optional service '{name}' updated.", "success")
            return redirect(url_for("vendor.dashboard"))
    return render_template("vendor/addon_form.html", addon=addon, form=form, errors=errors)


@bp.route("/addons/<int:addon_id>/delete", methods=["POST"])
def addon_delete(addon_id):
    addon = _my_addon_or_404(addon_id)
    name = addon.name
    db.session.delete(addon)
    db.session.commit()
    flash(f"Optional service '{name}' deleted.", "success")
    return redirect(url_for("vendor.dashboard"))


# ---------------------------------------------------------------------------
# Booked dates (Module 2, feature 1: couples can search for vendors free on their date)
# ---------------------------------------------------------------------------
@bp.route("/booked-dates/add", methods=["POST"])
def booked_date_add():
    profile = my_profile()
    day = parse_date(request.form.get("date"))
    if day is None or day < today_bd():
        flash("Choose today or a later date.", "danger")
    elif not profile.is_free_on(day):
        flash(f"{format_date(day)} is already marked as booked.", "warning")
    else:
        db.session.add(VendorBookedDate(vendor=profile, date=day))
        db.session.commit()
        flash(f"{format_date(day)} marked as booked.", "success")
    return redirect(url_for("vendor.dashboard") + "#booked-dates")


@bp.route("/booked-dates/<int:booked_id>/delete", methods=["POST"])
def booked_date_delete(booked_id):
    row = db.session.get(VendorBookedDate, booked_id)
    if row is None or row.vendor_id != my_profile().id:
        abort(404)
    day = row.date
  
    if holding_booking(row.vendor_id, day) is not None:
      flash(f"{format_date(day)} belongs to an accepted booking. Cancel the booking on the Requests page to free it.", "warning")
      return redirect(url_for("vendor.dashboard") + "#booked-dates")
      
    db.session.delete(row)
    db.session.commit()
    flash(f"{format_date(day)} is free again.", "success")
    return redirect(url_for("vendor.dashboard") + "#booked-dates")


# ---------------------------------------------------------------------------
# Portfolio photos
# ---------------------------------------------------------------------------
@bp.route("/photos/upload", methods=["POST"])
def photo_upload():
    profile = my_profile()
    files = [f for f in request.files.getlist("photos") if f and f.filename]
    if not files:
        flash("Choose at least one photo to upload.", "danger")
        return redirect(url_for("vendor.dashboard"))

    limit = photo_limit(profile)           # Module 3: paid plans allow more photos
    room_left = limit - len(profile.photos)
    if len(files) > room_left:
        flash(f"Your {plan_label(current_plan(profile))} plan keeps up to {limit} photos. "
              f"You have room for {max(room_left, 0)} more.", "danger")
        return redirect(url_for("vendor.dashboard"))

    saved = 0
    for file in files:
        filename, error = save_photo(file)
        if error:
            flash(error, "danger")
            continue
        db.session.add(PortfolioPhoto(vendor=profile, filename=filename))
        saved += 1
    db.session.commit()
    if saved:
        flash(f"{saved} photo{'s' if saved != 1 else ''} added to your portfolio.", "success")
    return redirect(url_for("vendor.dashboard"))


@bp.route("/photos/<int:photo_id>/delete", methods=["POST"])
def photo_delete(photo_id):
    photo = db.session.get(PortfolioPhoto, photo_id)
    if photo is None or photo.vendor_id != my_profile().id:
        abort(404)
    delete_photo_file(photo.filename)
    db.session.delete(photo)
    db.session.commit()
    flash("Photo removed.", "success")
    return redirect(url_for("vendor.dashboard"))
