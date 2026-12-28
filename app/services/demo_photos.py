"""Free-licence wedding photos for the home page and the demo vendors:  flask demo-photos

The photos come from Pexels (https://www.pexels.com/license/ : free to use, credit not required).
Each number is a Pexels photo id; its page is https://www.pexels.com/photo/<id>/
They show stages, food, hands and details, not faces, because the licence does not allow a photo to
suggest that the person in it recommends a business.

The files are saved in the uploads folder (not in git), so run the command once on each computer.
It is safe to run again: files already there are kept, and a vendor who has photos is left alone.
"""
import os

import requests
from flask import current_app

from ..extensions import db
from ..models import PortfolioPhoto, User, VendorProfile
from .uploads import looks_like_image

HOME_PHOTO = 28721955                      # mehndi and flowers at a Bangladeshi holud

CATEGORY_PHOTOS = {
    "Venue": 20499528,
    "Catering": 33430560,
    "Photography": 12200847,
    "Cinematography": 13884201,
    "Decoration": 33508474,
    "Makeup Artist": 318379,
    "Mehendi Artist": 28496968,
}

# The first photo is the one on the vendor's search card.
VENDOR_PHOTOS = {
    "shapla@ayojon.test": [33852468],
    "gulshanlake@ayojon.test": [41628616, 37958130],
    "bananilake@ayojon.test": [20499528, 18853305],
    "dhanmondirooftop@ayojon.test": [30562607],
    "rupali@ayojon.test": [12737817, 7340936, 36916402],
    "royalcatering@ayojon.test": [33430560, 39621982, 5878321],
    "alokchitro@ayojon.test": [17057198, 33574363],
    "lenslace@ayojon.test": [12200847, 14694819],
    "phoolbari@ayojon.test": [33508474, 31002035],
    "royaldecor@ayojon.test": [39797463, 39797459],
    "mayabi@ayojon.test": [318379, 8580708],
    "glowbridal@ayojon.test": [16468883, 9808451],
    "hennahaat@ayojon.test": [28496968, 13102907],
    "rongin@ayojon.test": [10424885],
    "chitrolekha@ayojon.test": [13884201],
}


def _path(filename):
    return os.path.join(current_app.config["UPLOAD_FOLDER"], filename)


def site_filename(name):
    """For example 'site-mehendi-artist.jpg'."""
    return "site-" + name.lower().replace(" ", "-") + ".jpg"


def site_photos():
    """{'home': filename, 'Venue': filename, ...}: only the photos that are really on this computer."""
    found = {}
    for name in ["home", *CATEGORY_PHOTOS]:
        if os.path.isfile(_path(site_filename(name))):
            found[name] = site_filename(name)
    return found


def download(photo_id, width, height):
    """One photo, cropped to the size we need."""
    response = requests.get(
        f"https://images.pexels.com/photos/{photo_id}/pexels-photo-{photo_id}.jpeg",
        params={"auto": "compress", "cs": "tinysrgb", "fit": "crop", "w": width, "h": height},
        headers={"User-Agent": "Mozilla/5.0 (Ayojon student project)"}, timeout=30)
    response.raise_for_status()
    return response.content


def _fetch(photo_id, filename, width, height):
    """Make sure the file is in the uploads folder. Returns True when it is."""
    path = _path(filename)
    if os.path.isfile(path):
        return True
    try:
        data = download(photo_id, width, height)
    except requests.RequestException:
        return False
    if looks_like_image(data) != "jpg":
        return False
    with open(path, "wb") as handle:
        handle.write(data)
    return True


def add_demo_photos():
    """Returns (photos on the home page, vendors that got photos, vendors left alone, ids that failed)."""
    failed = set()
    on_home = 0
    for name, photo_id, width, height in [("home", HOME_PHOTO, 1600, 1000)] + [
            (name, photo_id, 1200, 900) for name, photo_id in CATEGORY_PHOTOS.items()]:
        if _fetch(photo_id, site_filename(name), width, height):
            on_home += 1
        else:
            failed.add(photo_id)

    added, kept = [], []
    for email, photo_ids in VENDOR_PHOTOS.items():
        vendor = VendorProfile.query.join(User, VendorProfile.user_id == User.id).filter(User.email == email).first()
        if vendor is None:
            continue
        if vendor.photos:                       # their own photos always win
            kept.append(vendor.business_name)
            continue
        good = []
        for photo_id in photo_ids:
            filename = f"demo-{vendor.id}-{photo_id}.jpg"
            if _fetch(photo_id, filename, 1200, 900):
                good.append(filename)
            else:
                failed.add(photo_id)
        for filename in good:
            db.session.add(PortfolioPhoto(vendor=vendor, filename=filename))
        if good:
            added.append(vendor.business_name)
    db.session.commit()
    return on_home, added, kept, sorted(failed)
