"""Authenticated browser push-device registration routes."""

from flask import Blueprint, jsonify, request, send_from_directory, current_app
from flask_login import current_user, login_required

from ..extensions import db
from ..models import PushDevice

bp = Blueprint("push", __name__, url_prefix="/push")

sw_bp = Blueprint("push_service_worker", __name__)


@sw_bp.get("/firebase-messaging-sw.js")
def firebase_service_worker():
    response = send_from_directory(
        current_app.static_folder,
        "js/firebase-messaging-sw.js",
        mimetype="application/javascript",
    )
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response


@bp.post("/register")
@login_required
def register_device():
    data = request.get_json(silent=True) or {}
    token = data.get("token")

    if not isinstance(token, str) or not token.strip() or len(token) > 255:
        return jsonify({"error": "A valid Firebase messaging token is required."}), 400

    token = token.strip()

    try:
        device = PushDevice.query.filter_by(fid=token).first()

        if device:
            device.user_id = current_user.id
        else:
            device = PushDevice(user_id=current_user.id, fid=token)
            db.session.add(device)

        db.session.commit()

        return jsonify({"success": True, "message": "Device registered."}), 200

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Firebase device registration failed.")
        return jsonify({"error": "Device registration failed."}), 500


@bp.post("/unregister")
@login_required
def unregister_device():
    data = request.get_json(silent=True) or {}
    token = data.get("token")

    if not isinstance(token, str) or not token.strip():
        return jsonify({"error": "A valid Firebase messaging token is required."}), 400

    try:
        device = PushDevice.query.filter_by(
            fid=token.strip(),
            user_id=current_user.id,
        ).first()

        if device:
            db.session.delete(device)
            db.session.commit()

        return jsonify({"success": True, "message": "Device unregistered."}), 200

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Firebase device unregistration failed.")
        return jsonify({"error": "Device unregistration failed."}), 500
