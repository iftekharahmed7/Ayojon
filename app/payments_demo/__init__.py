"""Module 4: the demo payment page, used in development when the bKash sandbox keys are not set.

It looks like a payment step but moves no money and says so in big letters. It sends the user back
to our own callback with the same ?paymentID=...&status=... that bKash sends. The callback never
trusts the amount shown here: it reads the amount from the database.
Switched off in production (ALLOW_DEMO_PAYMENTS is False there).
"""
from flask import Blueprint, abort, current_app, redirect, render_template, request
from flask_login import login_required

from ..utils import is_safe_next

bp = Blueprint("payments_demo", __name__, url_prefix="/payments/demo")


@bp.before_request
def only_in_development():
    if not current_app.config.get("ALLOW_DEMO_PAYMENTS"):
        abort(404)


def _back_url():
    back = request.values.get("back", "")
    # The callback must be one of our own pages (never send the user to another site).
    if back.startswith(("http://", "https://")):
        root = request.url_root
        back = "/" + back[len(root):] if back.startswith(root) else ""
    return back if is_safe_next(back) else None


@bp.route("/<payment_id>")
@login_required
def page(payment_id):
    if _back_url() is None or not payment_id.startswith("DEMO-"):
        abort(404)
    return render_template("payments_demo/page.html", payment_id=payment_id,
                           amount=request.args.get("amount", ""), invoice=request.args.get("invoice", ""),
                           back=request.args.get("back", ""))


@bp.route("/<payment_id>/answer", methods=["POST"])
@login_required
def answer(payment_id):
    back = _back_url()
    status = request.form.get("status")
    if back is None or status not in ("success", "failure", "cancel") or not payment_id.startswith("DEMO-"):
        abort(400)
    joiner = "&" if "?" in back else "?"
    return redirect(f"{back}{joiner}paymentID={payment_id}&status={status}")
