"""Fixed lists used across the site. Change the site name here."""

SITE_NAME = "Ayojon"

ROLE_COUPLE = "couple"
ROLE_VENDOR = "vendor"
ROLE_ADMIN = "admin"

# Vendor application status
STATUS_DRAFT = "draft"          # started the application, not submitted yet
STATUS_PENDING = "pending"      # waiting for an admin
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"

CITIES = [
    "Dhaka", "Chattogram", "Sylhet", "Rajshahi", "Khulna", "Barishal",
    "Rangpur", "Mymensingh", "Cumilla", "Gazipur", "Narayanganj", "Cox's Bazar",
]

# (value stored in the database, label shown on screen)
TRADITIONS = [
    ("muslim", "Muslim"),
    ("hindu", "Hindu"),
    ("christian", "Christian"),
    ("buddhist", "Buddhist"),
    ("other", "Other / mixed"),
]
TRADITION_LABELS = dict(TRADITIONS)

GUEST_GROUPS = [
    ("bride_side", "Bride's side"),
    ("groom_side", "Groom's side"),
    ("family", "Family"),
    ("friends", "Friends"),
    ("vip", "VIP"),
]
GUEST_GROUP_LABELS = dict(GUEST_GROUPS)

MAX_GUESTS_PER_PROJECT = 5000

# Platform settings the admin can change: key -> (label, default value)
SETTING_DEFAULTS = {
    "commission_rate": ("Platform commission rate (%)", "10"),
    "plan_price_standard": ("Standard vendor plan price (BDT per month)", "1500"),
    "plan_price_premium": ("Premium vendor plan price (BDT per month)", "3500"),
    "support_email": ("Support email shown to users", "support@ayojon.test"),
}

# ----- Module 3, member 1: vendor plans ---------------------------------------
PLAN_FREE = "free"
PLAN_STANDARD = "standard"
PLAN_PREMIUM = "premium"
# (value stored in the database, label shown on screen)
PLANS = [(PLAN_FREE, "Free"), (PLAN_STANDARD, "Standard"), (PLAN_PREMIUM, "Premium")]
PLAN_LABELS = dict(PLANS)
PAID_PLANS = (PLAN_STANDARD, PLAN_PREMIUM)
# The admin sets the monthly price of each paid plan on the settings page.
PLAN_PRICE_SETTING = {PLAN_STANDARD: "plan_price_standard", PLAN_PREMIUM: "plan_price_premium"}
PLAN_MONTH_OPTIONS = (1, 3, 6, 12)       # how many months a vendor can pay for at once
PLAN_DAYS_PER_MONTH = 30
