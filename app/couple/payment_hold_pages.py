"""Pay-within-24-hours add-on: runs the release check and gives the templates payment_hold(booking).

No pages of its own. It only hooks into every request (at most one check a minute)."""
import logging
import time



from ..payment_hold_models import PaymentHold  # noqa: F401  (makes the table known to Alembic)
from ..services import payment_hold as hold_service
from . import bp

log = logging.getLogger("ayojon.payment_hold")
CHECK_EVERY = 60                     # seconds
_last_check = [0.0]


@bp.before_app_request
def _release_unpaid_dates():
    now = time.monotonic()
    if now - _last_check[0] < CHECK_EVERY:
        return
    _last_check[0] = now
    try:
        hold_service.sweep()
    except Exception:                # never break a page because of this check
        from ..extensions import db
        db.session.rollback()
        log.exception("Payment hold check failed")


@bp.app_context_processor
def _payment_hold_for_templates():
    return {"payment_hold": hold_service.info}
