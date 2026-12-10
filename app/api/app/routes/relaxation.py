"""Relaxation audio ambience, coping presets, and session log routes for Mahasiswa."""

import uuid

from flask import Blueprint, jsonify, request

from ..services.relaxation_service import (
    RelaxationNotFoundError,
    RelaxationValidationError,
    create_relaxation_log,
    get_relaxation_options,
    get_relaxation_summary,
    list_relaxation_logs,
    update_relaxation_log,
)
from ..utils import get_current_user_id, parse_json_object, role_required

relaxation_bp = Blueprint("relaxation", __name__)


@relaxation_bp.get("/options")
@role_required("mahasiswa")
def options():
    """Return available ambience sounds, audio tracks, and coping techniques."""
    return jsonify(get_relaxation_options()), 200


@relaxation_bp.get("/logs")
@role_required("mahasiswa")
def get_logs():
    """List relaxation and coping logs owned by the authenticated student."""
    limit_raw = request.args.get("limit", "20")
    try:
        limit = int(limit_raw)
        logs = list_relaxation_logs(
            user_id=get_current_user_id(),
            technique=request.args.get("technique"),
            limit=limit,
        )
    except (ValueError, RelaxationValidationError) as exc:
        message = (
            str(exc) if isinstance(exc, RelaxationValidationError) else "limit must be an integer."
        )
        return jsonify({"error": "Bad request", "message": message}), 400

    return jsonify({"logs": [item.to_dict() for item in logs]}), 200


@relaxation_bp.post("/logs")
@role_required("mahasiswa")
def post_log():
    """Record a completed or started relaxation/coping session."""
    try:
        payload = parse_json_object(RelaxationValidationError)
        log = create_relaxation_log(get_current_user_id(), payload)
    except RelaxationValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400
    except RelaxationNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify({"log": log.to_dict()}), 201


@relaxation_bp.patch("/logs/<uuid:log_id>")
@role_required("mahasiswa")
def patch_log(log_id: uuid.UUID):
    """Update a student's relaxation log (e.g., final duration or switched ambience)."""
    try:
        payload = parse_json_object(RelaxationValidationError)
        log = update_relaxation_log(get_current_user_id(), log_id, payload)
    except RelaxationValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400
    except RelaxationNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify({"log": log.to_dict()}), 200


@relaxation_bp.get("/summary")
@role_required("mahasiswa")
def summary():
    """Return aggregate relaxation usage statistics for the authenticated student."""
    return jsonify(get_relaxation_summary(get_current_user_id())), 200
