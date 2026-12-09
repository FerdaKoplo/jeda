"""Agenda and routine management routes for Mahasiswa."""

import uuid

from flask import Blueprint, jsonify, request

from ..services.routine_service import (
    RoutineValidationError,
    build_daily_summary,
    create_routine_for_user,
    delete_routine_for_user,
    get_routine_for_user,
    list_routines_for_user,
    update_routine_for_user,
)
from ..utils import get_current_user_id, role_required

routines_bp = Blueprint("routines", __name__)


def _parse_json_object() -> dict:
    """Extract a JSON object body or raise RoutineValidationError."""
    payload = request.get_json(silent=True)
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise RoutineValidationError("JSON object body is required.")
    return payload


@routines_bp.get("", strict_slashes=False)
@role_required("mahasiswa")
def list_routines():
    """List agenda and routine items with optional date, month, category, or status filters."""
    try:
        routines = list_routines_for_user(
            user_id=get_current_user_id(),
            date_filter=request.args.get("date"),
            month_filter=request.args.get("month"),
            category=request.args.get("category"),
            status=request.args.get("status"),
        )
    except RoutineValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400

    return jsonify({"routines": [item.to_dict() for item in routines]}), 200


@routines_bp.get("/summary")
@role_required("mahasiswa")
def daily_summary():
    """Return daily agenda detail, sleep adequacy feedback, and coping suggestions."""
    try:
        summary = build_daily_summary(
            user_id=get_current_user_id(),
            date_filter=request.args.get("date"),
        )
    except RoutineValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400

    return jsonify(summary), 200


@routines_bp.post("", strict_slashes=False)
@role_required("mahasiswa")
def create_routine():
    """Create a new academic, sleep, or activity routine item."""
    try:
        payload = _parse_json_object()
        routine = create_routine_for_user(get_current_user_id(), payload)
    except RoutineValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400

    return jsonify({"routine": routine.to_dict()}), 201


@routines_bp.get("/<uuid:routine_id>")
@role_required("mahasiswa")
def get_routine(routine_id: uuid.UUID):
    """Fetch a single routine owned by the authenticated student."""
    routine = get_routine_for_user(get_current_user_id(), routine_id)
    if routine is None:
        return jsonify({"error": "Not found", "message": "Routine not found."}), 404
    return jsonify({"routine": routine.to_dict()}), 200


@routines_bp.patch("/<uuid:routine_id>")
@role_required("mahasiswa")
def update_routine(routine_id: uuid.UUID):
    """Update status, schedule, or details for a student's routine."""
    try:
        payload = _parse_json_object()
        routine = update_routine_for_user(get_current_user_id(), routine_id, payload)
    except RoutineValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400

    if routine is None:
        return jsonify({"error": "Not found", "message": "Routine not found."}), 404
    return jsonify({"routine": routine.to_dict()}), 200


@routines_bp.delete("/<uuid:routine_id>")
@role_required("mahasiswa")
def delete_routine(routine_id: uuid.UUID):
    """Delete a student's routine item."""
    deleted = delete_routine_for_user(get_current_user_id(), routine_id)
    if not deleted:
        return jsonify({"error": "Not found", "message": "Routine not found."}), 404
    return jsonify({"deleted": True, "id": str(routine_id)}), 200
