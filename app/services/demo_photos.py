"""Free-licence wedding photos for the pages and the demo vendors:  flask demo-photos

The photos come from Pexels (https://www.pexels.com/license/ : free to use, credit not required).
Each number is a Pexels photo id; its page is https://www.pexels.com/photo/<id>/
They show stages, food, hands and details, not faces, because the licence does not allow a photo to
suggest that the person in it recommends a business.

The files are saved in the uploads folder (not in git), so run the command once on each computer.
It is safe to run again: files already there are kept, missing ones are added, and a vendor who uploaded
their own photos is left alone.

On Render the uploads folder is emptied at every restart. There the build step downloads the files into
photo-cache/ (flask demo-photos --download-only), which stays, and every start copies them back.
"""
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import current_app

from ..extensions import db
from ..models import PortfolioPhoto, User, VendorProfile
from .uploads import looks_like_image

# Home page category boxes. Our own pictures (static/img) first, free photos for the rest.
CATEGORY_PICTURES = {"Mehendi Artist": "mehendi", "Decoration": "stage", "Venue": "reception"}
CATEGORY_PHOTOS = {
    "Catering": 33430560,
    "Photography": 12200847,
    "Cinematography": 13884201,
    "Makeup Artist": 318379,
}

# The wide strip at the top of a page.
BANNER_PHOTOS = {
    "arches": 14703685,                    # white flower arches
    "mehndi": 28721955,                    # hands with mehndi and holud flowers
    "table": 29040932,
    "flowers": 29040987,
    "canopy": 33417234,                    # red flower canopy
    "candles": 35985244,
    "gold": 10282431,
    "garden": 37710815,
    "rose": 13671597,
    "drapes": 27940585,                    # yellow and red stage
    "columns": 34808249,
}

# Page (start of the endpoint name) -> banner. The first match wins. Pages that are not listed
# (home, log in and sign up, a vendor's own page, checkout, invoices, QR codes, admin) stay without one.
PAGE_BANNERS = [
    ("main.vendors", "arches"),
    ("main.shared_schedule", "flowers"),
    ("notifications.", "rose"),
    ("couple.dashboard", "mehndi"),
    ("couple.project", "mehndi"),
    ("couple.guest_qr_codes", None),
    ("couple.guest", "table"),
    ("couple.checklist", "flowers"),
    ("couple.timeline", "flowers"),
    ("couple.ceremony", "flowers"),
    ("couple.calendar", "flowers"),
    ("couple.my_wedding", "canopy"),
    ("couple.builder", "canopy"),
    ("couple.package_comparison", "canopy"),
    ("couple.booking", "candles"),
    ("couple.quote_request", "candles"),
    ("couple.review", "candles"),
    ("couple.budget", "gold"),
    ("couple.payment_history", "gold"),
    ("couple.planner", "garden"),
    ("couple.chat", "garden"),
    ("vendor.plan_receipt", None),
    ("vendor.plan", "drapes"),
    ("vendor.analytics", "drapes"),
    ("vendor.reviews", "drapes"),
    ("vendor.", "columns"),
]

# The first photo is the one on the vendor's search card.
VENDOR_PHOTOS = {
    "shapla@ayojon.test": [33852468, 35985217, 33911554],
    "gulshanlake@ayojon.test": [41628616, 37958130],
    "bananilake@ayojon.test": [20499528, 18853305],
    "dhanmondirooftop@ayojon.test": [30562607, 30198265],
    "rupali@ayojon.test": [12737817, 7340936, 36916402],
    "royalcatering@ayojon.test": [33430560, 39621982, 5878321],
    "alokchitro@ayojon.test": [17057198, 33574363],
    "lenslace@ayojon.test": [12200847, 14694819],
    "phoolbari@ayojon.test": [33508474, 31002035],
    "royaldecor@ayojon.test": [39797463, 39797459],
    "mayabi@ayojon.test": [318379, 8580708],
    "glowbridal@ayojon.test": [16468883, 9808451],
    "hennahaat@ayojon.test": [28496968, 13102907],
    "rongin@ayojon.test": [10424885, 38380703, 36216935],
    "chitrolekha@ayojon.test": [13884201, 38058996],
}


def _path(filename):
    return os.path.join(current_app.config["UPLOAD_FOLDER"], filename)


def site_filename(name):
    """For example 'site-mehendi-artist.jpg'."""
    return "site-" + name.lower().replace(" ", "-") + ".jpg"


def site_photos():
    """{'Catering': filename, 'Makeup Artist': filename, ...}: only the photos that are really on this computer."""
    found = {}
    for name in CATEGORY_PHOTOS:
        if os.path.isfile(_path(site_filename(name))):
            found[name] = site_filename(name)
    return found


# Our own pictures (in static/img, so they come with git): one for each part of a wedding.
# picture, title on the home page, vendor category to open, link text, words in a function's name
WEDDING_STAGES = [
    ("engagement", "Engagement", "Photography", "Find photographers", ("engagement", "ring")),
    ("mehendi", "Mehendi", "Mehendi Artist", "Find mehendi artists", ("mehendi", "mehndi", "henna")),
    ("holud", "Gaye Holud", "Decoration", "Find holud stages", ("holud", "haldi", "turmeric")),
    ("stage", "Wedding stage", "Decoration", "Find stage decorators", ("ceremony", "akdh", "akth", "nikah", "biye", "wedding")),
    ("reception", "Reception", "Venue", "Find venues", ("reception", "bou bhaat", "walima")),
    ("flowers", "Flowers and decor", "Decoration", "Find decorators", ()),
]


def stage_photo(function_name):
    """'Gaye Holud' -> 'img/holud.jpg' for the timeline. None when no picture fits."""
    name = (function_name or "").lower()
    # Reception is checked before the main ceremony: "Wedding reception" is a reception.
    for picture, _title, _category, _link, words in sorted(WEDDING_STAGES, key=lambda stage: stage[0] == "stage"):
        if any(re.search(rf"\b{word}", name) for word in words):
            return f"img/{picture}.jpg"
    return None


def page_banner(endpoint):
    """The file for the strip at the top of this page, or None."""
    for start, name in PAGE_BANNERS:
        if (endpoint or "").startswith(start):
            filename = site_filename(f"banner-{name}") if name else None
            return filename if filename and os.path.isfile(_path(filename)) else None
    return None


def download(photo_id, width, height):
    """One photo, cropped to the size we need."""
    response = requests.get(
        f"https://images.pexels.com/photos/{photo_id}/pexels-photo-{photo_id}.jpeg",
        params={"auto": "compress", "cs": "tinysrgb", "fit": "crop", "w": width, "h": height},
        headers={"User-Agent": "Mozilla/5.0 (Ayojon student project)"}, timeout=30)
    response.raise_for_status()
    return response.content


PAGE_SIZE, BANNER_SIZE, VENDOR_SIZE = (1200, 900), (1600, 440), (1200, 900)


def _cached(photo_id, width, height):
    folder = os.path.join(os.path.dirname(current_app.root_path), "photo-cache")
    return os.path.join(folder, f"{photo_id}-{width}x{height}.jpg")


def fill_cache():
    """Download every photo into photo-cache/. Returns how many are there. Needs no database."""
    wanted = [(photo_id, *PAGE_SIZE) for photo_id in CATEGORY_PHOTOS.values()]
    wanted += [(photo_id, *BANNER_SIZE) for photo_id in BANNER_PHOTOS.values()]
    wanted += [(photo_id, *VENDOR_SIZE) for ids in VENDOR_PHOTOS.values() for photo_id in ids]
    todo = {_cached(*photo): photo for photo in wanted}
    os.makedirs(os.path.dirname(next(iter(todo))), exist_ok=True)

    def save(item):
        path, photo = item
        if not os.path.isfile(path):
            try:
                data = download(*photo)
            except requests.RequestException:
                return False
            if looks_like_image(data) != "jpg":
                return False
            with open(path, "wb") as handle:
                handle.write(data)
        return True

    with ThreadPoolExecutor(max_workers=6) as pool:
        return sum(pool.map(save, todo.items()))


def _fetch(photo_id, filename, width, height):
    """Make sure the file is in the uploads folder. Returns True when it is."""
    path = _path(filename)
    if os.path.isfile(path):
        return True
    if os.path.isfile(_cached(photo_id, width, height)):
        shutil.copyfile(_cached(photo_id, width, height), path)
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
    """Returns (photos on the pages, vendors that got photos, vendors left alone, ids that failed)."""
    failed = set()
    on_pages = 0
    files = [(photo_id, site_filename(name), *PAGE_SIZE) for name, photo_id in CATEGORY_PHOTOS.items()]
    files += [(photo_id, site_filename(f"banner-{name}"), *BANNER_SIZE) for name, photo_id in BANNER_PHOTOS.items()]
    for photo_id, filename, width, height in files:
        if _fetch(photo_id, filename, width, height):
            on_pages += 1
        else:
            failed.add(photo_id)

    added, kept = [], []
    for email, photo_ids in VENDOR_PHOTOS.items():
        vendor = VendorProfile.query.join(User, VendorProfile.user_id == User.id).filter(User.email == email).first()
        if vendor is None:
            continue
        have = {photo.filename for photo in vendor.photos}
        if any(not filename.startswith(f"demo-{vendor.id}-") for filename in have):
            kept.append(vendor.business_name)   # their own photos always win
            continue
        good = []
        for photo_id in photo_ids:
            filename = f"demo-{vendor.id}-{photo_id}.jpg"
            if not _fetch(photo_id, filename, *VENDOR_SIZE):      # also brings back a file that was lost
                failed.add(photo_id)
            elif filename not in have:
                good.append(filename)
        for filename in good:
            db.session.add(PortfolioPhoto(vendor=vendor, filename=filename))
        if good:
            added.append(vendor.business_name)
    db.session.commit()
    return on_pages, added, kept, sorted(failed)
