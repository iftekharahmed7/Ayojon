"""Database tables.

Common:    User, ServiceCategory, Setting, ActivityLog
Vendor:    VendorProfile, Package, PackageInclusion, AddOn, PortfolioPhoto
Couple:    WeddingProject, ChecklistTask, Guest, Ceremony
Templates: ChecklistTemplate, CeremonyTemplate (managed by the admin)
"""
from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from . import constants as c
from .extensions import db


def utcnow():
    """Current UTC time without tzinfo (how we store timestamps)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# --------------------------------------------------------------------------
# Common
# --------------------------------------------------------------------------
class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    phone = db.Column(db.String(20), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)  # couple / vendor / admin
    active = db.Column(db.Boolean, nullable=False, default=True)
    # Module 3 (notifications): False = in-app notifications only, no emails.
    email_notifications = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    vendor_profile = db.relationship(
        "VendorProfile", back_populates="user", uselist=False,
        foreign_keys="VendorProfile.user_id", cascade="all, delete-orphan",
    )
    project = db.relationship(
        "WeddingProject", back_populates="owner", uselist=False,
        cascade="all, delete-orphan",
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_active(self):  # used by Flask-Login
        return self.active

    @property
    def is_couple(self):
        return self.role == c.ROLE_COUPLE

    @property
    def is_vendor(self):
        return self.role == c.ROLE_VENDOR

    @property
    def is_admin(self):
        return self.role == c.ROLE_ADMIN


class ServiceCategory(db.Model):
    __tablename__ = "service_categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False, unique=True)
    active = db.Column(db.Boolean, nullable=False, default=True)

    vendors = db.relationship("VendorProfile", back_populates="category")


class Setting(db.Model):
    """Platform settings as key/value pairs (commission rate, plan prices...)."""
    __tablename__ = "settings"

    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.String(255), nullable=False)


class ActivityLog(db.Model):
    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action = db.Column(db.String(60), nullable=False, index=True)
    detail = db.Column(db.String(255), nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User")


# --------------------------------------------------------------------------
# Vendor side (Module 1, feature 1)
# --------------------------------------------------------------------------
class VendorProfile(db.Model):
    __tablename__ = "vendor_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    business_name = db.Column(db.String(150), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("service_categories.id"), nullable=False)
    city = db.Column(db.String(60), nullable=False)
    contact_phone = db.Column(db.String(20), nullable=False)
    contact_email = db.Column(db.String(255), nullable=True)
    description = db.Column(db.Text, nullable=False, default="")
    license_number = db.Column(db.String(60), nullable=True)
    # Map position for "Vendor Search & Discovery with Maps". Empty = not on the map.
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    # Average stars and number of ratings. Empty / 0 = not rated yet. Module 3 reviews will update these.
    rating_avg = db.Column(db.Float, nullable=True)
    rating_count = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    # Module 3 vendor plans: "free", "standard" or "premium". A paid plan lasts until plan_expires_on
    # (inclusive). Use app.services.plans.current_plan(), which treats an expired plan as free.
    plan = db.Column(db.String(20), nullable=False, default="free", server_default="free")
    plan_expires_on = db.Column(db.Date, nullable=True)

    status = db.Column(db.String(20), nullable=False, default=c.STATUS_DRAFT, index=True)
    rejection_reason = db.Column(db.Text, nullable=True)
    submitted_at = db.Column(db.DateTime, nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="vendor_profile", foreign_keys=[user_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])
    category = db.relationship("ServiceCategory", back_populates="vendors")
    packages = db.relationship(
        "Package", back_populates="vendor", cascade="all, delete-orphan",
        order_by="Package.price",
    )
    addons = db.relationship(
        "AddOn", back_populates="vendor", cascade="all, delete-orphan",
        order_by="AddOn.name",
    )
    photos = db.relationship(
        "PortfolioPhoto", back_populates="vendor", cascade="all, delete-orphan",
        order_by="PortfolioPhoto.id",
    )
    booked_dates = db.relationship(
        "VendorBookedDate", back_populates="vendor", cascade="all, delete-orphan",
        order_by="VendorBookedDate.date",
    )

    def is_free_on(self, day):
        """True when the vendor has no booking on this date."""
        return all(booked.date != day for booked in self.booked_dates)

    @property
    def is_approved(self):
        return self.status == c.STATUS_APPROVED

    @property
    def starting_price(self):
        prices = [p.price for p in self.packages]
        return min(prices) if prices else None

    @property
    def starting_package(self):
        """The cheapest package, or None."""
        return min(self.packages, key=lambda package: package.price, default=None)

    @property
    def is_on_map(self):
        return self.latitude is not None and self.longitude is not None


class Package(db.Model):
    __tablename__ = "packages"

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    price = db.Column(db.Numeric(12, 2), nullable=False)
    # True for prices per guest (catering): the builder multiplies by the guest count.
    price_per_guest = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    description = db.Column(db.String(500), nullable=False, default="")
    # Shown in the package comparison, one item per line.
    exclusions = db.Column(db.Text, nullable=False, default="", server_default="")
    extra_charges = db.Column(db.Text, nullable=False, default="", server_default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    vendor = db.relationship("VendorProfile", back_populates="packages")
    inclusions = db.relationship(
        "PackageInclusion", back_populates="package", cascade="all, delete-orphan",
        order_by="PackageInclusion.position",
    )

    @property
    def exclusion_list(self):
        return [line for line in self.exclusions.splitlines() if line]

    @property
    def extra_charge_list(self):
        return [line for line in self.extra_charges.splitlines() if line]


class PackageInclusion(db.Model):
    """One line of 'what is included' in a package."""
    __tablename__ = "package_inclusions"

    id = db.Column(db.Integer, primary_key=True)
    package_id = db.Column(db.Integer, db.ForeignKey("packages.id"), nullable=False, index=True)
    text = db.Column(db.String(200), nullable=False)
    position = db.Column(db.Integer, nullable=False, default=0)

    package = db.relationship("Package", back_populates="inclusions")


class AddOn(db.Model):
    """Optional extra service a vendor offers on top of a package."""
    __tablename__ = "addons"

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    price = db.Column(db.Numeric(12, 2), nullable=False)
    description = db.Column(db.String(255), nullable=False, default="")

    vendor = db.relationship("VendorProfile", back_populates="addons")


class PortfolioPhoto(db.Model):
    __tablename__ = "portfolio_photos"

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id"), nullable=False, index=True)
    filename = db.Column(db.String(120), nullable=False)
    caption = db.Column(db.String(120), nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    vendor = db.relationship("VendorProfile", back_populates="photos")


# --------------------------------------------------------------------------
# Couple side (Module 1, features 2, 3 and 4)
# --------------------------------------------------------------------------
class WeddingProject(db.Model):
    __tablename__ = "wedding_projects"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    title = db.Column(db.String(150), nullable=False)
    wedding_date = db.Column(db.Date, nullable=False)
    city = db.Column(db.String(60), nullable=False)
    tradition = db.Column(db.String(30), nullable=False)
    total_budget = db.Column(db.Numeric(14, 2), nullable=False)

    # What the couple typed during setup. Never changed by the guest list.
    expected_guest_count = db.Column(db.Integer, nullable=False)
    # Live headcount: number of guests on the guest list. Updated by the guest list.
    guest_count = db.Column(db.Integer, nullable=False, default=0)

    # Random token for the read-only schedule link shared with family.
    share_token = db.Column(db.String(64), nullable=True, unique=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    owner = db.relationship("User", back_populates="project")
    tasks = db.relationship("ChecklistTask", back_populates="project", cascade="all, delete-orphan")
    guests = db.relationship("Guest", back_populates="project", cascade="all, delete-orphan")
    ceremonies = db.relationship("Ceremony", back_populates="project", cascade="all, delete-orphan")

    @property
    def tradition_label(self):
        return c.TRADITION_LABELS.get(self.tradition, self.tradition)


class ChecklistTask(db.Model):
    __tablename__ = "checklist_tasks"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("wedding_projects.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    due_date = db.Column(db.Date, nullable=True)
    is_done = db.Column(db.Boolean, nullable=False, default=False)
    completed_at = db.Column(db.DateTime, nullable=True)

    # True for tasks the system created from the wedding date.
    is_auto = db.Column(db.Boolean, nullable=False, default=False)
    # For auto tasks: how many days before the wedding the task is due.
    days_before = db.Column(db.Integer, nullable=True)
    # True once the couple sets their own deadline, so we stop moving it.
    date_locked = db.Column(db.Boolean, nullable=False, default=False)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    project = db.relationship("WeddingProject", back_populates="tasks")


class Guest(db.Model):
    __tablename__ = "guests"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("wedding_projects.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20), nullable=True)
    group = db.Column("guest_group", db.String(30), nullable=False, index=True)
    qr_token = db.Column(db.String(64), unique=True, nullable=True, index=True)
    checked_in_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    project = db.relationship("WeddingProject", back_populates="guests")

    @property
    def group_label(self):
        return c.GUEST_GROUP_LABELS.get(self.group, self.group)


class Ceremony(db.Model):
    """One wedding function (gaye holud, main ceremony, reception...)."""
    __tablename__ = "ceremonies"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("wedding_projects.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    date = db.Column(db.Date, nullable=False)
    time = db.Column(db.Time, nullable=True)
    venue = db.Column(db.String(200), nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    project = db.relationship("WeddingProject", back_populates="ceremonies")


# --------------------------------------------------------------------------
# Templates the admin manages
# --------------------------------------------------------------------------
class ChecklistTemplate(db.Model):
    """A task that is copied into every new wedding project's checklist."""
    __tablename__ = "checklist_templates"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    days_before = db.Column(db.Integer, nullable=False)   # due this many days before the wedding
    tradition = db.Column(db.String(30), nullable=True)   # None = every tradition
    active = db.Column(db.Boolean, nullable=False, default=True)


class CeremonyTemplate(db.Model):
    """A ready-made wedding function couples can add with one click."""
    __tablename__ = "ceremony_templates"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(255), nullable=False, default="")
    offset_days = db.Column(db.Integer, nullable=False, default=0)  # relative to the wedding date
    default_time = db.Column(db.Time, nullable=True)
    is_core = db.Column(db.Boolean, nullable=False, default=False)  # part of the standard set
    active = db.Column(db.Boolean, nullable=False, default=True)


# --------------------------------------------------------------------------
# Vendor search & discovery (Module 2, feature 1)
# --------------------------------------------------------------------------
class VendorBookedDate(db.Model):
    """A date on which a vendor is already booked (not available)."""
    __tablename__ = "vendor_booked_dates"
    __table_args__ = (db.UniqueConstraint("vendor_id", "date"),)

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id"), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False)

    vendor = db.relationship("VendorProfile", back_populates="booked_dates")


class ShortlistItem(db.Model):
    """A vendor a couple saved with "Add to My Wedding"."""
    __tablename__ = "shortlist_items"
    __table_args__ = (db.UniqueConstraint("user_id", "vendor_id"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id", ondelete="CASCADE"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    vendor = db.relationship("VendorProfile")


# --------------------------------------------------------------------------
# Custom package builder (Module 2, feature 2)
# --------------------------------------------------------------------------
class CustomPackage(db.Model):
    """A couple's own package: one vendor package per category, plus optional add-ons."""
    __tablename__ = "custom_packages"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("wedding_projects.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    project = db.relationship("WeddingProject")
    items = db.relationship("CustomPackageItem", back_populates="custom_package",
                            cascade="all, delete-orphan", order_by="CustomPackageItem.id")
    addons = db.relationship("CustomPackageAddOn", back_populates="custom_package",
                             cascade="all, delete-orphan", order_by="CustomPackageAddOn.id")
    budgets = db.relationship("CategoryBudget", back_populates="custom_package",
                              cascade="all, delete-orphan", order_by="CategoryBudget.id")


class CustomPackageItem(db.Model):
    """The vendor package chosen for one category."""
    __tablename__ = "custom_package_items"

    id = db.Column(db.Integer, primary_key=True)
    custom_package_id = db.Column(db.Integer, db.ForeignKey("custom_packages.id"), nullable=False, index=True)
    package_id = db.Column(db.Integer, db.ForeignKey("packages.id", ondelete="CASCADE"), nullable=False)

    custom_package = db.relationship("CustomPackage", back_populates="items")
    package = db.relationship("Package")


class CustomPackageAddOn(db.Model):
    """An optional add-on ticked in the custom package."""
    __tablename__ = "custom_package_addons"

    id = db.Column(db.Integer, primary_key=True)
    custom_package_id = db.Column(db.Integer, db.ForeignKey("custom_packages.id"), nullable=False, index=True)
    addon_id = db.Column(db.Integer, db.ForeignKey("addons.id", ondelete="CASCADE"), nullable=False)

    custom_package = db.relationship("CustomPackage", back_populates="addons")
    addon = db.relationship("AddOn")


class CategoryBudget(db.Model):
    """How much of the wedding budget the couple sets aside for one category."""
    __tablename__ = "category_budgets"
    __table_args__ = (db.UniqueConstraint("custom_package_id", "category_id"),)

    id = db.Column(db.Integer, primary_key=True)
    custom_package_id = db.Column(db.Integer, db.ForeignKey("custom_packages.id"), nullable=False, index=True)
    category_id = db.Column(db.Integer, db.ForeignKey("service_categories.id"), nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)

    custom_package = db.relationship("CustomPackage", back_populates="budgets")
    category = db.relationship("ServiceCategory")


# --------------------------------------------------------------------------
# Quote requests (Member 3)
# --------------------------------------------------------------------------
class QuoteRequest(db.Model):
    """A couple's request for a quotation from a wedding vendor."""
    __tablename__ = "quote_requests"

    id = db.Column(db.Integer, primary_key=True)

    # Link this quotation request to the original availability-approved request.
    booking_request_id = db.Column(
        db.Integer,
        db.ForeignKey("booking_requests.id", ondelete="RESTRICT"),
        nullable=True,
        unique=True,
        index=True,
    )

    # Who requested the quotation and which wedding it belongs to.
    project_id = db.Column(
        db.Integer,
        db.ForeignKey("wedding_projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    couple_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Vendor receiving the request.
    vendor_id = db.Column(
        db.Integer,
        db.ForeignKey("vendor_profiles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Historical snapshots: these won't change if the vendor edits their profile.
    vendor_name_snapshot = db.Column(db.String(150), nullable=False)
    category_name_snapshot = db.Column(db.String(80), nullable=False)

    # Wedding details at the time the request was submitted.
    wedding_date = db.Column(db.Date, nullable=False)
    guest_count = db.Column(db.Integer, nullable=False)

    requirements = db.Column(db.Text, nullable=False)
    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
    )

    project = db.relationship("WeddingProject")
    couple = db.relationship("User", foreign_keys=[couple_id])
    vendor = db.relationship("VendorProfile", foreign_keys=[vendor_id])
    booking_request = db.relationship("BookingRequest")




class VendorQuote(db.Model):
    """An itemized quotation submitted by a vendor for a quote request."""
    __tablename__ = "vendor_quotes"
    __table_args__ = (
        db.UniqueConstraint("request_id", "revision"),
    )

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(
        db.Integer,
        db.ForeignKey("quote_requests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    revision = db.Column(db.Integer, nullable=False, default=1)
    subtotal = db.Column(db.Numeric(12, 2), nullable=False)
    discount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    total = db.Column(db.Numeric(12, 2), nullable=False)

    notes = db.Column(db.Text, nullable=False, default="")
    valid_until = db.Column(db.Date, nullable=True)

    status = db.Column(
        db.String(20),
        nullable=False,
        default="offered",
        server_default="offered",
        index=True,
    )

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    quote_request = db.relationship("QuoteRequest", backref="quotes")
    items = db.relationship(
        "QuotationItem",
        back_populates="quote",
        cascade="all, delete-orphan",
        order_by="QuotationItem.id",
    )


class QuotationItem(db.Model):
    """One priced service or item inside a vendor quotation."""
    __tablename__ = "quotation_items"

    id = db.Column(db.Integer, primary_key=True)
    quote_id = db.Column(
        db.Integer,
        db.ForeignKey("vendor_quotes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    description = db.Column(db.String(200), nullable=False)
    quantity = db.Column(db.Numeric(10, 2), nullable=False, default=1)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    line_total = db.Column(db.Numeric(12, 2), nullable=False)

    quote = db.relationship("VendorQuote", back_populates="items")



class QuoteMessage(db.Model):
    """A message exchanged between a couple and vendor about a quote."""
    __tablename__ = "quote_messages"

    id = db.Column(db.Integer, primary_key=True)

    request_id = db.Column(
        db.Integer,
        db.ForeignKey("quote_requests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    sender_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    body = db.Column(db.Text, nullable=False)
    read_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    quote_request = db.relationship("QuoteRequest", backref="messages")
    sender = db.relationship("User", foreign_keys=[sender_id])



class Booking(db.Model):
    """A booking created after a couple accepts a vendor's quotation."""
    __tablename__ = "bookings"

    id = db.Column(db.Integer, primary_key=True)

    request_id = db.Column(
        db.Integer,
        db.ForeignKey("quote_requests.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )

    booking_request_id = db.Column(
        db.Integer,
        db.ForeignKey("booking_requests.id", ondelete="RESTRICT"),
        nullable=True,
        unique=True,
        index=True,
    )

    quote_id = db.Column(
        db.Integer,
        db.ForeignKey("vendor_quotes.id", ondelete="RESTRICT"),
        nullable=False,
    )

    project_id = db.Column(
        db.Integer,
        db.ForeignKey("wedding_projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    vendor_id = db.Column(
        db.Integer,
        db.ForeignKey("vendor_profiles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    category_id = db.Column(
        db.Integer,
        db.ForeignKey("service_categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    wedding_date = db.Column(db.Date, nullable=False)

    agreed_amount = db.Column(db.Numeric(12, 2), nullable=False)
    deposit_amount = db.Column(db.Numeric(12, 2), nullable=False)

    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending_deposit",
        server_default="pending_deposit",
        index=True,
    )

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    confirmed_at = db.Column(db.DateTime, nullable=True)

    quote_request = db.relationship("QuoteRequest")
    booking_request = db.relationship("BookingRequest")
    quote = db.relationship("VendorQuote")
    project = db.relationship("WeddingProject")
    vendor = db.relationship("VendorProfile")
    category = db.relationship("ServiceCategory")



class PaymentTransaction(db.Model):
    """Tracks deposit payment attempts through a payment gateway."""
    __tablename__ = "payment_transactions"

    id = db.Column(db.Integer, primary_key=True)

    booking_id = db.Column(
        db.Integer,
        db.ForeignKey("bookings.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    provider = db.Column(db.String(30), nullable=False)
    merchant_reference = db.Column(db.String(100), nullable=False, unique=True)
    provider_invoice_number = db.Column(
        db.String(100),
        nullable=True,
        unique=True,
    )
    provider_transaction_id = db.Column(
        db.String(150),
        nullable=True,
        unique=True,
    )
    # Module 4: the gateway's own payment id (bKash paymentID), used to execute the payment.
    provider_payment_id = db.Column(
        db.String(100),
        nullable=True,
        unique=True,
    )

    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(
        db.String(3),
        nullable=False,
        default="BDT",
        server_default="BDT",
    )

    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )

    idempotency_key = db.Column(
        db.String(100),
        nullable=False,
        unique=True,
    )

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    verified_at = db.Column(db.DateTime, nullable=True)

    booking = db.relationship("Booking", backref="payments")




class CommissionLedger(db.Model):
    """Records Ayyojon's commission for a completed booking."""
    __tablename__ = "commission_ledger"

    id = db.Column(db.Integer, primary_key=True)

    booking_id = db.Column(
        db.Integer,
        db.ForeignKey("bookings.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )

    vendor_id = db.Column(
        db.Integer,
        db.ForeignKey("vendor_profiles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    category_id = db.Column(
        db.Integer,
        db.ForeignKey("service_categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    gross_amount = db.Column(db.Numeric(12, 2), nullable=False)
    commission_rate = db.Column(db.Numeric(5, 2), nullable=False)
    commission_amount = db.Column(db.Numeric(12, 2), nullable=False)
    vendor_net_amount = db.Column(db.Numeric(12, 2), nullable=False)

    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    booking = db.relationship("Booking")
    vendor = db.relationship("VendorProfile")
    category = db.relationship("ServiceCategory")

# --------------------------------------------------------------------------
# Notifications
# --------------------------------------------------------------------------
class Notification(db.Model):
    """An in-app notification for a user."""
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    title = db.Column(db.String(120), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    link = db.Column(db.String(500), nullable=True)

    is_read = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default="0",
        index=True,
    )

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", foreign_keys=[user_id])

# --------------------------------------------------------------------------
# Firebase Push Devices
# --------------------------------------------------------------------------
class PushDevice(db.Model):
    """A browser/device registered for Firebase Cloud Messaging."""
    __tablename__ = "push_devices"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    fid = db.Column(db.String(255), nullable=False, unique=True, index=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
    )

    user = db.relationship("User", foreign_keys=[user_id])
