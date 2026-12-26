import uuid

from flask import Blueprint, jsonify, request

from ..services.emergency_service import (
    EmergencyNotFoundError,
    EmergencyValidationError,
    get_emergency_contacts,
    get_emergency_log_for_user,
    list_emergency_logs,
    trigger_panic_button,
)
from ..utils import get_current_user_id, role_required

emergency_bp = Blueprint("emergency", __name__)


@emergency_bp.get("/contacts")
@role_required("mahasiswa")
def contacts():
    return jsonify({"contacts": get_emergency_contacts()}), 200


@emergency_bp.post("/trigger")
@role_required("mahasiswa")
def trigger():
    try:
        log, contact_list = trigger_panic_button(get_current_user_id())
    except EmergencyNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify({"emergency_log": log.to_dict(), "contacts": contact_list}), 201


@emergency_bp.get("/logs")
@role_required("mahasiswa")
def get_logs():
    limit_raw = request.args.get("limit", "20")
    try:
        limit = int(limit_raw)
        logs = list_emergency_logs(
            user_id=get_current_user_id(),
            status=request.args.get("status"),
            limit=limit,
        )
    except (ValueError, EmergencyValidationError) as exc:
        message = (
            str(exc) if isinstance(exc, EmergencyValidationError) else "limit must be an integer."
        )
        return jsonify({"error": "Bad request", "message": message}), 400

    return jsonify({"logs": [item.to_dict() for item in logs]}), 200


@emergency_bp.get("/logs/<uuid:log_id>")
@role_required("mahasiswa")
def get_log(log_id: uuid.UUID):
    try:
        log = get_emergency_log_for_user(get_current_user_id(), log_id)
    except EmergencyNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify({"emergency_log": log.to_dict()}), 200
