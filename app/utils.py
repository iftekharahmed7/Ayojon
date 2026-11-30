"""Small helpers shared by every blueprint: reading form values, formatting,
settings, activity log and login redirects."""
import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from flask import request, url_for
from flask_login import current_user

from . import constants as c
from .extensions import db
from .models import ActivityLog, Setting

BD_TZ = ZoneInfo("Asia/Dhaka")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def today_bd():
    """Today's date in Bangladesh."""
    return datetime.now(BD_TZ).date()


def is_htmx():
    """True when the request was sent by HTMX (so we return a page fragment)."""
    return request.headers.get("HX-Request") == "true"


# ----- reading form values -------------------------------------------------
def clean(value, max_len=None):
    """One-line text: trim and collapse spaces. Returns '' for missing values."""
    value = " ".join((value or "").split())
    if max_len is not None:
        value = value[:max_len]
    return value


def clean_multiline(value, max_len=None):
    value = (value or "").replace("\r\n", "\n").strip()
    if max_len is not None:
        value = value[:max_len]
    return value


def parse_date(value):
    """'2026-12-25' -> date, anything else -> None."""
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None


def parse_time(value):
    """'19:30' -> time, anything else -> None."""
    try:
        return time.fromisoformat((value or "").strip()[:5])
    except ValueError:
        return None


def parse_int(value, minimum=None, maximum=None):
    """Whole number inside the limits, or None."""
    try:
        number = int((value or "").strip())
    except ValueError:
        return None
    if minimum is not None and number < minimum:
        return None
    if maximum is not None and number > maximum:
        return None
    return number


def parse_money(value, maximum=Decimal("9999999999")):
    """Amount in taka (commas allowed) greater than zero, or None."""
    text = (value or "").replace(",", "").replace("৳", "").strip()
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0 or amount > maximum:
        return None
    return amount.quantize(Decimal("0.01"))


def is_valid_email(value):
    return bool(value) and len(value) <= 255 and bool(EMAIL_RE.match(value))


def normalise_phone(value):
    """Return a tidy phone number, or None if it does not look like one.

    Bangladeshi mobiles are stored as 01XXXXXXXXX. Other numbers (for example
    relatives abroad) are kept in +country format.
    """
    text = re.sub(r"[\s\-().]", "", value or "")
    if text.startswith("+880"):
        text = "0" + text[4:]
    elif text.startswith("880") and len(text) == 13:
        text = "0" + text[3:]
    if re.fullmatch(r"01[3-9]\d{8}", text):
        return text
    if re.fullmatch(r"\+\d{8,15}", text):
        return text
    return None


def escape_like(text):
    """Escape % and _ so user text is matched literally in a LIKE search."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ----- formatting (also registered as template filters) --------------------
def format_bdt(value):
    """800000 -> '৳8,00,000' (lakh/crore grouping used in Bangladesh)."""
    if value is None:
        return "-"
    value = Decimal(value).quantize(Decimal("0.01"))
    sign = "-" if value < 0 else ""
    value = abs(value)
    whole = int(value)
    paisa = int((value - whole) * 100)
    digits = str(whole)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        digits = ",".join(parts + [tail])
    text = f"{sign}৳{digits}"
    if paisa:
        text += f".{paisa:02d}"
    return text


def format_date(value, weekday=False):
    """date -> '5 Dec 2026' (or 'Sat, 5 Dec 2026')."""
    if value is None:
        return "-"
    text = f"{value.day} {value:%b %Y}"
    return f"{value:%a}, {text}" if weekday else text


def format_time(value):
    """time -> '7:30 PM'."""
    if value is None:
        return ""
    return value.strftime("%I:%M %p").lstrip("0")


def format_datetime(value):
    """Stored UTC datetime -> Bangladesh time, '5 Dec 2026, 7:30 PM'."""
    if value is None:
        return "-"
    local = value.replace(tzinfo=ZoneInfo("UTC")).astimezone(BD_TZ)
    return f"{format_date(local.date())}, {format_time(local.time())}"


# ----- settings and activity log -------------------------------------------
def get_setting(key):
    row = db.session.get(Setting, key)
    if row is not None:
        return row.value
    return c.SETTING_DEFAULTS[key][1]


def set_setting(key, value):
    row = db.session.get(Setting, key)
    if row is None:
        db.session.add(Setting(key=key, value=value))
    else:
        row.value = value


def log_activity(action, detail="", user=None):
    """Add a line to the admin's activity log. Caller commits."""
    if user is None and current_user.is_authenticated:
        user = current_user
    db.session.add(ActivityLog(
        user_id=user.id if user is not None else None,
        action=action,
        detail=(detail or "")[:255],
    ))


# ----- login redirects ------------------------------------------------------
def is_safe_next(target):
    """Only allow redirects back to pages on this site."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return False
    site = urlsplit(request.host_url)
    dest = urlsplit(urljoin(request.host_url, target))
    return dest.scheme in ("http", "https") and dest.netloc == site.netloc


def home_for(user):
    """Where each role lands after logging in."""
    if user.is_admin:
        return url_for("admin.dashboard")
    if user.is_vendor:
        return url_for("vendor.home")
    return url_for("couple.dashboard")
