"""Starting data: service categories, checklist and function templates, settings.

seed_base()  safe to run many times; only adds what is missing.
seed_demo()  demo accounts and vendors for local development only.
"""
from datetime import time, timedelta
from decimal import Decimal

from . import constants as c
from .extensions import db
from .models import (AddOn, Ceremony, CeremonyTemplate, ChecklistTemplate, Guest, Package,
                     PackageInclusion, ServiceCategory, Setting, User, VendorBookedDate, VendorProfile, WeddingProject,
                     utcnow)
from .services.checklist import build_checklist
from .utils import today_bd

DEFAULT_CATEGORIES = [
    "Venue", "Catering", "Photography", "Cinematography", "Decoration",
    "Makeup Artist", "Mehendi Artist",
]

# (task, days before the wedding, tradition or None for everyone)
DEFAULT_CHECKLIST = [
    ("Agree the total budget with both families", 180, None),
    ("Draft the guest list with both families", 170, None),
    ("Book the venue for each function", 150, None),
    ("Book the caterer and choose the menu", 120, None),
    ("Book the photographer and cinematographer", 120, None),
    ("Book the decorator and choose the stage theme", 100, None),
    ("Order the bride's and groom's outfits", 90, None),
    ("Choose and order jewellery", 90, None),
    ("Book the makeup artist", 75, None),
    ("Design and print the invitation cards", 60, None),
    ("Book the kazi for the nikah", 45, "muslim"),
    ("Book the purohit for the ceremony", 45, "hindu"),
    ("Confirm the church and the pastor", 45, "christian"),
    ("Arrange the monks and the temple for the blessing", 45, "buddhist"),
    ("Arrange the officiant and the marriage registration", 45, "other"),
    ("Send out the invitations", 30, None),
    ("Book the mehendi artist", 30, None),
    ("Arrange transport for the families and guests", 21, None),
    ("Final outfit fitting", 10, None),
    ("Give the final guest count to the caterer", 10, None),
    ("Prepare the gaye holud items (dala, flowers, turmeric)", 7, None),
    ("Confirm arrival times with every vendor", 5, None),
    ("Settle the remaining vendor payments", 1, None),
]

# (name, description, days from the wedding date, default time, part of the standard set)
DEFAULT_CEREMONIES = [
    ("Engagement", "Ring exchange with both families", -30, time(19, 0), False),
    ("Mehendi Night", "Henna evening with music", -3, time(18, 0), False),
    ("Gaye Holud", "Turmeric ceremony", -2, time(18, 0), True),
    ("Main Ceremony", "The wedding ceremony", 0, time(19, 0), True),
    ("Reception (Bou Bhaat)", "Reception hosted by the groom's family", 2, time(19, 0), True),
]


def seed_base():
    """Add default categories, templates and settings that are not in the database yet."""
    added = 0
    existing = {row.name for row in ServiceCategory.query.all()}
    for name in DEFAULT_CATEGORIES:
        if name not in existing:
            db.session.add(ServiceCategory(name=name))
            added += 1

    if ChecklistTemplate.query.count() == 0:
        for title, days_before, tradition in DEFAULT_CHECKLIST:
            db.session.add(ChecklistTemplate(title=title, days_before=days_before, tradition=tradition))
            added += 1

    if CeremonyTemplate.query.count() == 0:
        for name, description, offset_days, default_time, is_core in DEFAULT_CEREMONIES:
            db.session.add(CeremonyTemplate(name=name, description=description, offset_days=offset_days,
                                            default_time=default_time, is_core=is_core))
            added += 1

    for key, (_label, default) in c.SETTING_DEFAULTS.items():
        if db.session.get(Setting, key) is None:
            db.session.add(Setting(key=key, value=default))
            added += 1

    db.session.commit()
    return added


def create_admin(name, email, password):
    """Create an admin account. Returns (user, created)."""
    email = email.strip().lower()
    user = User.query.filter_by(email=email).first()
    if user is not None:
        return user, False
    user = User(name=name, email=email, phone="01700000000", role=c.ROLE_ADMIN)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user, True


# ---------------------------------------------------------------------------
# Demo data (local development only)
# ---------------------------------------------------------------------------
DEMO_PASSWORD = "demo12345"

# (business, owner, email, category, city, status, description, packages, add-ons)
DEMO_VENDORS = [
    ("Shapla Convention Hall", "Rafiq Hasan", "shapla@ayojon.test", "Venue", "Dhaka", c.STATUS_APPROVED,
     "Air-conditioned hall in Mirpur with parking and a separate dining floor.",
     [("Evening Hall Booking", 180000, ["Hall for 5 hours", "Seating for 400 guests", "Stage and sound system", "Parking for 60 cars"]),
      ("Full Day Booking", 260000, ["Hall for 10 hours", "Seating for 600 guests", "Stage and sound system", "Bridal room", "Generator backup"])],
     [("Extra hour", 20000, "Per additional hour"), ("Projector and screen", 8000, "")]),
    ("Rupali Caterers", "Shirin Akter", "rupali@ayojon.test", "Catering", "Dhaka", c.STATUS_APPROVED,
     "Traditional kacchi and plain polao menus served by our own staff.",
     [("Kacchi Menu", 950, ["Mutton kacchi biryani", "Chicken roast", "Jali kabab", "Borhani", "Firni"]),
      ("Polao Menu", 780, ["Plain polao", "Chicken roast", "Beef rezala", "Salad", "Borhani", "Jorda"])],
     [("Live fuchka counter", 15000, "For up to 300 guests")]),
    ("Alokchitro Photography", "Tanvir Rahman", "alokchitro@ayojon.test", "Photography", "Dhaka", c.STATUS_APPROVED,
     "Candid and traditional wedding photography with a two-person team.",
     [("Single Event", 35000, ["Two photographers", "6 hours of coverage", "300 edited photos", "Online gallery"]),
      ("Three Event Package", 90000, ["Two photographers", "Holud, wedding and reception", "900 edited photos", "One printed album"])],
     [("Extra printed album", 9000, "30 pages")]),
    ("Phoolbari Decor", "Nasrin Sultana", "phoolbari@ayojon.test", "Decoration", "Chattogram", c.STATUS_APPROVED,
     "Fresh flower stages and entrance gates for holud and wedding nights.",
     [("Holud Stage", 60000, ["Marigold stage", "Entrance gate", "Dala table", "Fairy lights"]),
      ("Wedding Stage", 120000, ["Fresh flower stage", "Entrance gate", "Walkway", "Stage lighting", "Guest table centrepieces"])],
     []),
    ("Mayabi Makeover", "Farzana Islam", "mayabi@ayojon.test", "Makeup Artist", "Sylhet", c.STATUS_APPROVED,
     "Bridal makeup and hair, at your home or at our studio.",
     [("Bridal Makeup", 18000, ["Makeup and hair", "Saree draping", "Touch-up kit"])],
     [("Home service", 3000, "Inside the city")]),
    ("Rongin Mehendi", "Sadia Karim", "rongin@ayojon.test", "Mehendi Artist", "Dhaka", c.STATUS_PENDING,
     "Bridal and guest mehendi.", [], []),
    ("Chitrolekha Films", "Imran Hossain", "chitrolekha@ayojon.test", "Cinematography", "Dhaka", c.STATUS_PENDING,
     "Wedding films and highlight reels.", [], []),
    # More approved vendors, so search and the custom package builder have choices.
    ("Gulshan Lake View", "Kamrul Islam", "gulshanlake@ayojon.test", "Venue", "Dhaka", c.STATUS_APPROVED,
     "Lakeside lawn and hall in Gulshan for up to 700 guests.",
     [("Lakeside Wedding Night", 445000, ["Hall and lawn for 6 hours", "Seating for 700 guests", "Stage and sound", "Valet parking"])],
     [("Extra hour of hall booking", 25000, "Per additional hour"), ("Generator backup", 10000, "Full evening")]),
    ("Banani Lake View", "Shafiq Ahmed", "bananilake@ayojon.test", "Venue", "Dhaka", c.STATUS_APPROVED,
     "Banquet hall facing Banani lake.",
     [("Full Evening", 350000, ["Hall for 5 hours", "Seating for 500 guests", "Stage and sound"])], []),
    ("Dhanmondi Rooftop Venue", "Lamia Haque", "dhanmondirooftop@ayojon.test", "Venue", "Dhaka", c.STATUS_APPROVED,
     "Open rooftop for small holud and reception nights.",
     [("Rooftop Evening", 230000, ["Rooftop for 5 hours", "Seating for 250 guests", "Fairy lights"])],
     [("Rain cover", 15000, "Canopy over the whole rooftop")]),
    ("Lens & Lace Photography", "Arif Chowdhury", "lenslace@ayojon.test", "Photography", "Dhaka", c.STATUS_APPROVED,
     "Candid wedding photography, 8+ years.",
     [("Silver", 40000, ["6 hours", "1 photographer", "150 photos"]),
      ("Gold", 75000, ["10 hours", "2 photographers", "300 photos", "Video"]),
      ("Platinum", 120000, ["Full day", "3 photographers", "Film", "2 albums"])],
     [("Drone shots", 8000, ""), ("Extra printed album", 5000, ""), ("Same-day edit video", 12000, "")]),
    ("Royal Catering", "Habib Rahman", "royalcatering@ayojon.test", "Catering", "Dhaka", c.STATUS_APPROVED,
     "Mughlai menus for large weddings.",
     [("Royal Kacchi", 1200, ["Kacchi biryani", "Roast", "Rezala", "Borhani", "Firni"])],
     [("Dessert bar", 20000, "Sweets and pitha counter")]),
    ("Glow Bridal Studio", "Ritu Sen", "glowbridal@ayojon.test", "Makeup Artist", "Dhaka", c.STATUS_APPROVED,
     "Bridal and family makeup in Banani.",
     [("Bridal Makeup Deluxe", 60000, ["Holud, wedding and reception looks", "Hair styling", "Saree draping"])], []),
    ("Royal Decor", "Mithila Das", "royaldecor@ayojon.test", "Decoration", "Dhaka", c.STATUS_APPROVED,
     "Stage, entrance and table decoration in Dhaka.",
     [("Grand Stage", 210000, ["Fresh flower stage", "Entrance gate", "Walkway", "Lighting"])], []),
    ("Henna Haat", "Nadia Akter", "hennahaat@ayojon.test", "Mehendi Artist", "Dhaka", c.STATUS_APPROVED,
     "Bridal and guest mehendi at home.",
     [("Bridal Mehendi", 10000, ["Bride's hands and feet", "Organic henna"])], []),
]

# Map position (latitude, longitude) of each demo vendor.
DEMO_LOCATIONS = {
    "shapla@ayojon.test": (23.8069, 90.3687), "rupali@ayojon.test": (23.7509, 90.3935),
    "alokchitro@ayojon.test": (23.7461, 90.3742), "phoolbari@ayojon.test": (22.3569, 91.7832),
    "mayabi@ayojon.test": (24.8949, 91.8687), "gulshanlake@ayojon.test": (23.7925, 90.4078),
    "bananilake@ayojon.test": (23.7940, 90.4043), "dhanmondirooftop@ayojon.test": (23.7465, 90.3760),
    "lenslace@ayojon.test": (23.7808, 90.4194), "royalcatering@ayojon.test": (23.7380, 90.3950),
    "glowbridal@ayojon.test": (23.7806, 90.4000), "royaldecor@ayojon.test": (23.8103, 90.4125),
    "hennahaat@ayojon.test": (23.7590, 90.3880),
}
# Booked dates, as days from today. Day 120 is the demo couple's wedding day.
DEMO_BOOKED_DAYS = {
    "bananilake@ayojon.test": [120], "dhanmondirooftop@ayojon.test": [119, 120],
    "lenslace@ayojon.test": [125], "shapla@ayojon.test": [90],
}
# Caterers charge per guest.
PER_GUEST_VENDORS = {"rupali@ayojon.test", "royalcatering@ayojon.test"}

# Demo ratings (average stars, number of ratings) until couples can write reviews in Module 3.
DEMO_RATINGS = {
    "shapla@ayojon.test": (4.3, 41), "rupali@ayojon.test": (4.6, 58), "alokchitro@ayojon.test": (4.7, 33),
    "phoolbari@ayojon.test": (4.1, 17), "mayabi@ayojon.test": (4.4, 22), "gulshanlake@ayojon.test": (4.8, 36),
    "bananilake@ayojon.test": (4.5, 29), "dhanmondirooftop@ayojon.test": (3.9, 14),
    "lenslace@ayojon.test": (4.8, 64), "royalcatering@ayojon.test": (4.2, 47),
    "glowbridal@ayojon.test": (4.6, 25), "royaldecor@ayojon.test": (4.0, 19),
}
# (vendor, package): (what is not included, possible extra charges), one item per line.
DEMO_PACKAGE_DETAILS = {
    ("shapla@ayojon.test", "Evening Hall Booking"): ("Food and drinks\nDecoration", "Overtime: 20,000 taka per hour"),
    ("shapla@ayojon.test", "Full Day Booking"): ("Food and drinks\nDecoration", "Overtime: 20,000 taka per hour"),
    ("gulshanlake@ayojon.test", "Lakeside Wedding Night"): ("Food and drinks", "Service charge: 10%\nOvertime: 25,000 taka per hour"),
    ("bananilake@ayojon.test", "Full Evening"): ("Food and drinks\nValet parking", "Service charge: 10%"),
    ("dhanmondirooftop@ayojon.test", "Rooftop Evening"): ("Food and drinks\nGenerator", "Cleaning: 5,000 taka"),
    ("rupali@ayojon.test", "Kacchi Menu"): ("Plates for outside guests\nSoft drinks", "Fewer than 100 guests: 10% more"),
    ("rupali@ayojon.test", "Polao Menu"): ("Soft drinks", "Fewer than 100 guests: 10% more"),
    ("royalcatering@ayojon.test", "Royal Kacchi"): ("Soft drinks\nCake", "Delivery outside Dhaka: 15,000 taka"),
    ("alokchitro@ayojon.test", "Single Event"): ("Printed album\nVideo", "Extra hour: 4,000 taka"),
    ("alokchitro@ayojon.test", "Three Event Package"): ("Video", "Extra hour: 4,000 taka\nTravel outside Dhaka"),
    ("lenslace@ayojon.test", "Silver"): ("Printed album\nVideo", "Extra hour: 5,000 taka"),
    ("lenslace@ayojon.test", "Gold"): ("Printed album", "Extra hour: 5,000 taka"),
    ("lenslace@ayojon.test", "Platinum"): ("Drone shots", "Travel outside Dhaka"),
    ("phoolbari@ayojon.test", "Wedding Stage"): ("Sound system", "Setting up overnight: 8,000 taka"),
    ("royaldecor@ayojon.test", "Grand Stage"): ("Sound system\nTable flowers", "Setting up overnight: 10,000 taka"),
    ("mayabi@ayojon.test", "Bridal Makeup"): ("Jewellery", "Travel outside Sylhet"),
    ("glowbridal@ayojon.test", "Bridal Makeup Deluxe"): ("Jewellery\nFamily makeup", "Start before 8 AM: 3,000 taka"),
}

DEMO_GUESTS = [
    ("Abdul Karim", "01711000001", "bride_side"), ("Rokeya Begum", "01711000002", "bride_side"),
    ("Mahmud Hasan", "01811000003", "groom_side"), ("Salma Khatun", "01811000004", "groom_side"),
    ("Jahanara Imam", None, "family"), ("Tareq Aziz", "01911000006", "family"),
    ("Nabila Chowdhury", "01611000007", "friends"), ("Fahim Shahriar", "01511000008", "friends"),
    ("Dr. Anwar Hossain", "01711000009", "vip"),
]


def fill_demo_details():
    """Add the Module 2 details to the demo vendors, also the ones made before Module 2.
    Never changes something a vendor has already filled in."""
    for email, (average, count) in DEMO_RATINGS.items():
        user = User.query.filter_by(email=email).first()
        profile = user.vendor_profile if user is not None else None
        if profile is None:
            continue
        if profile.rating_count == 0:
            profile.rating_avg, profile.rating_count = average, count
        for package in profile.packages:
            exclusions, extra_charges = DEMO_PACKAGE_DETAILS.get((email, package.name), ("", ""))
            package.exclusions = package.exclusions or exclusions
            package.extra_charges = package.extra_charges or extra_charges


def seed_demo():
    """Create demo accounts. All of them use DEMO_PASSWORD."""
    seed_base()
    categories = {row.name: row for row in ServiceCategory.query.all()}
    created = []

    admin, was_created = create_admin("Demo Admin", "admin@ayojon.test", DEMO_PASSWORD)
    if was_created:
        created.append(("admin", admin.email))

    for index, (business, owner, email, category, city, status, description,
                packages, addons) in enumerate(DEMO_VENDORS):
        if User.query.filter_by(email=email).first() is not None:
            continue
        phone = f"0171200{index:04d}"
        user = User(name=owner, email=email, phone=phone, role=c.ROLE_VENDOR)
        user.set_password(DEMO_PASSWORD)
        profile = VendorProfile(
            user=user, business_name=business, category=categories[category], city=city,
            contact_phone=phone, contact_email=email, description=description,
            license_number=f"TRAD/DSCC/{1000 + index}/2026", status=status, submitted_at=utcnow(),
        )
        if status == c.STATUS_APPROVED:
            profile.reviewed_at = utcnow()
            profile.reviewed_by = admin
        if email in DEMO_LOCATIONS:
            profile.latitude, profile.longitude = DEMO_LOCATIONS[email]
        for days in DEMO_BOOKED_DAYS.get(email, []):
            profile.booked_dates.append(VendorBookedDate(date=today_bd() + timedelta(days=days)))
        for name, price, inclusions in packages:
            package = Package(vendor=profile, name=name, price=Decimal(price),
                              price_per_guest=email in PER_GUEST_VENDORS)
            package.inclusions = [PackageInclusion(text=text, position=i)
                                  for i, text in enumerate(inclusions)]
        for name, price, note in addons:
            AddOn(vendor=profile, name=name, price=Decimal(price), description=note)
        db.session.add(user)
        created.append((f"vendor ({status})", email))

    db.session.flush()
    fill_demo_details()

    couple_email = "couple@ayojon.test"
    if User.query.filter_by(email=couple_email).first() is None:
        couple = User(name="Nusrat Jahan", email=couple_email, phone="01713000001", role=c.ROLE_COUPLE)
        couple.set_password(DEMO_PASSWORD)
        wedding_date = today_bd() + timedelta(days=120)
        project = WeddingProject(
            owner=couple, title="Nusrat & Rafi's wedding", wedding_date=wedding_date, city="Dhaka",
            tradition="muslim", total_budget=Decimal("1200000"), expected_guest_count=350,
        )
        db.session.add(couple)
        build_checklist(project)
        for name, phone, group in DEMO_GUESTS:
            db.session.add(Guest(project=project, name=name, phone=phone, group=group))
        project.guest_count = len(DEMO_GUESTS)
        for template in CeremonyTemplate.query.filter_by(is_core=True).all():
            db.session.add(Ceremony(project=project, name=template.name, time=template.default_time,
                                    date=wedding_date + timedelta(days=template.offset_days)))
        created.append(("couple", couple_email))

    new_email = "newcouple@ayojon.test"
    if User.query.filter_by(email=new_email).first() is None:
        new_couple = User(name="Tasnim Rahman", email=new_email, phone="01713000002", role=c.ROLE_COUPLE)
        new_couple.set_password(DEMO_PASSWORD)
        db.session.add(new_couple)
        created.append(("couple (no project yet)", new_email))

    db.session.commit()
    return created
