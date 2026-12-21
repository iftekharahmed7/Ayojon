"""Feature 01: Vendor Profile & Package Management."""
from flask import g, jsonify, request, url_for

from ..extensions import db
from ..models import AddOn, Package, PackageInclusion, PortfolioPhoto
from ..services.plans import photo_limit
from ..services.uploads import delete_photo_file, save_photo
from ..utils import log_activity
from ..vendor.routes import read_addon_form, read_package_form, read_profile_form
from . import NO_JSON, bp, error, json_body, validation_error, vendor_required


# ----- how each record looks in JSON ---------------------------------------
def package_json(package):
    return {
        "id": package.id,
        "name": package.name,
        "price": float(package.price),
        "description": package.description,
        "inclusions": [item.text for item in package.inclusions],
    }


def addon_json(addon):
    return {"id": addon.id, "name": addon.name, "price": float(addon.price),
            "description": addon.description}


def photo_json(photo):
    return {"id": photo.id, "url": url_for("main.uploaded_file", filename=photo.filename, _external=True)}


def profile_json(profile):
    return {
        "id": profile.id,
        "business_name": profile.business_name,
        "category_id": profile.category_id,
        "category": profile.category.name,
        "city": profile.city,
        "contact_phone": profile.contact_phone,
        "contact_email": profile.contact_email,
        "description": profile.description,
        "status": profile.status,
        "packages": [package_json(package) for package in profile.packages],
        "addons": [addon_json(addon) for addon in profile.addons],
        "photos": [photo_json(photo) for photo in profile.photos],
    }


def my_package(package_id):
    """The package with this id, only if it belongs to the logged-in vendor."""
    package = db.session.get(Package, package_id)
    return package if package is not None and package.vendor_id == g.profile.id else None


def my_addon(addon_id):
    addon = db.session.get(AddOn, addon_id)
    return addon if addon is not None and addon.vendor_id == g.profile.id else None


# ----- business profile ------------------------------------------------------
@bp.route("/vendor/profile", methods=["GET"])
@vendor_required
def get_vendor_profile():
    """The vendor's own business profile with its packages, optional services and photos."""
    return jsonify(profile_json(g.profile))


@bp.route("/vendor/profile", methods=["PUT"])
@vendor_required
def update_vendor_profile():
    """Change the business name, category, city, contact details and description."""
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    data = read_profile_form(errors, form)
    if errors:
        return validation_error(errors)
    for field, value in data.items():
        setattr(g.profile, field, value)
    db.session.commit()
    return jsonify(message="Business profile updated.", profile=profile_json(g.profile))


@bp.route("/vendor/profile", methods=["DELETE"])
@vendor_required
def delete_vendor_profile():
    """Remove the business profile with all its packages, optional services and photos.
    The login account stays, so the vendor can apply again."""
    for photo in g.profile.photos:
        delete_photo_file(photo.filename)
    log_activity("vendor.profile_deleted", g.profile.business_name, user=g.user)
    db.session.delete(g.profile)
    db.session.commit()
    return jsonify(message="Business profile, packages, optional services and photos deleted.")


# ----- packages ---------------------------------------------------------------
@bp.route("/vendor/packages", methods=["GET"])
@vendor_required
def list_packages():
    """All packages of the logged-in vendor, cheapest first."""
    return jsonify(packages=[package_json(package) for package in g.profile.packages])


@bp.route("/vendor/packages", methods=["POST"])
@vendor_required
def create_package():
    """Add a package with a name, a price and the list of what is included."""
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    name, price, description, inclusions = read_package_form(errors, form)
    if errors:
        return validation_error(errors)
    package = Package(vendor=g.profile, name=name, price=price, description=description)
    package.inclusions = [PackageInclusion(text=text, position=i) for i, text in enumerate(inclusions)]
    db.session.add(package)
    db.session.commit()
    return jsonify(message="Package added.", package=package_json(package)), 201


@bp.route("/vendor/packages/<int:package_id>", methods=["GET"])
@vendor_required
def get_package(package_id):
    """One package of the logged-in vendor."""
    package = my_package(package_id)
    if package is None:
        return error("Package not found.", 404)
    return jsonify(package_json(package))


@bp.route("/vendor/packages/<int:package_id>", methods=["PUT"])
@vendor_required
def update_package(package_id):
    """Change a package's name, price, description and inclusions."""
    package = my_package(package_id)
    if package is None:
        return error("Package not found.", 404)
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    name, price, description, inclusions = read_package_form(errors, form)
    if errors:
        return validation_error(errors)
    package.name, package.price, package.description = name, price, description
    package.inclusions = [PackageInclusion(text=text, position=i) for i, text in enumerate(inclusions)]
    db.session.commit()
    return jsonify(message="Package updated.", package=package_json(package))


@bp.route("/vendor/packages/<int:package_id>", methods=["DELETE"])
@vendor_required
def delete_package(package_id):
    """Delete a package."""
    package = my_package(package_id)
    if package is None:
        return error("Package not found.", 404)
    db.session.delete(package)
    db.session.commit()
    return jsonify(message="Package deleted.")


# ----- optional services (add-ons) ------------------------------------------
@bp.route("/vendor/addons", methods=["GET"])
@vendor_required
def list_addons():
    """All optional services of the logged-in vendor."""
    return jsonify(addons=[addon_json(addon) for addon in g.profile.addons])


@bp.route("/vendor/addons", methods=["POST"])
@vendor_required
def create_addon():
    """Add an optional service couples can pay for on top of a package."""
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    name, price, description = read_addon_form(errors, form)
    if errors:
        return validation_error(errors)
    addon = AddOn(vendor=g.profile, name=name, price=price, description=description)
    db.session.add(addon)
    db.session.commit()
    return jsonify(message="Optional service added.", addon=addon_json(addon)), 201


@bp.route("/vendor/addons/<int:addon_id>", methods=["PUT"])
@vendor_required
def update_addon(addon_id):
    """Change an optional service's name, price and description."""
    addon = my_addon(addon_id)
    if addon is None:
        return error("Optional service not found.", 404)
    form = json_body()
    if form is None:
        return error(NO_JSON, 400)
    errors = {}
    name, price, description = read_addon_form(errors, form)
    if errors:
        return validation_error(errors)
    addon.name, addon.price, addon.description = name, price, description
    db.session.commit()
    return jsonify(message="Optional service updated.", addon=addon_json(addon))


@bp.route("/vendor/addons/<int:addon_id>", methods=["DELETE"])
@vendor_required
def delete_addon(addon_id):
    """Delete an optional service."""
    addon = my_addon(addon_id)
    if addon is None:
        return error("Optional service not found.", 404)
    db.session.delete(addon)
    db.session.commit()
    return jsonify(message="Optional service deleted.")


# ----- portfolio photos --------------------------------------------------------
@bp.route("/vendor/photos", methods=["POST"])
@vendor_required
def upload_photo():
    """Upload one portfolio photo. Send it as form-data in a field called 'photo'."""
    file = request.files.get("photo")
    if file is None or not file.filename:
        return error("Send the image as form-data in a field called 'photo'.", 400)
    limit = photo_limit(g.profile)          # Module 3: paid plans allow more photos
    if len(g.profile.photos) >= limit:
        return error(f"You can keep up to {limit} photos. Delete one first.", 400)
    filename, problem = save_photo(file)
    if problem:
        return error(problem, 400)
    photo = PortfolioPhoto(vendor=g.profile, filename=filename)
    db.session.add(photo)
    db.session.commit()
    return jsonify(message="Photo added to your portfolio.", photo=photo_json(photo)), 201


@bp.route("/vendor/photos/<int:photo_id>", methods=["DELETE"])
@vendor_required
def delete_photo(photo_id):
    """Remove a portfolio photo."""
    photo = db.session.get(PortfolioPhoto, photo_id)
    if photo is None or photo.vendor_id != g.profile.id:
        return error("Photo not found.", 404)
    delete_photo_file(photo.filename)
    db.session.delete(photo)
    db.session.commit()
    return jsonify(message="Photo removed.")
