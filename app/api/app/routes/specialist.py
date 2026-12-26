import uuid

from flask import Blueprint, Response, jsonify, request

from ..services.specialist_service import (
    SpecialistNotFoundError,
    SpecialistValidationError,
    export_mental_health_report_csv,
    get_specialist_stats,
    list_emergencies_for_specialist,
    list_students_for_specialist,
    update_emergency_for_specialist,
)
from ..utils import parse_json_object, role_required

specialist_bp = Blueprint("specialist", __name__)


@specialist_bp.get("/stats")
@role_required("spesialis")
def stats():
    return jsonify(get_specialist_stats()), 200


@specialist_bp.get("/students")
@role_required("spesialis")
def students():
    limit_raw = request.args.get("limit", "20")
    try:
        limit = int(limit_raw)
        rows = list_students_for_specialist(
            risk_status=request.args.get("risk_status"),
            limit=limit,
        )
    except (ValueError, SpecialistValidationError) as exc:
        message = (
            str(exc) if isinstance(exc, SpecialistValidationError) else "limit must be an integer."
        )
        return jsonify({"error": "Bad request", "message": message}), 400

    return jsonify({"students": rows}), 200


@specialist_bp.get("/emergencies")
@role_required("spesialis")
def emergencies():
    limit_raw = request.args.get("limit", "20")
    try:
        limit = int(limit_raw)
        rows = list_emergencies_for_specialist(
            status=request.args.get("status"),
            limit=limit,
        )
    except (ValueError, SpecialistValidationError) as exc:
        message = (
            str(exc) if isinstance(exc, SpecialistValidationError) else "limit must be an integer."
        )
        return jsonify({"error": "Bad request", "message": message}), 400

    return jsonify({"emergencies": rows}), 200


@specialist_bp.patch("/emergencies/<uuid:log_id>")
@role_required("spesialis")
def patch_emergency(log_id: uuid.UUID):
    try:
        payload = parse_json_object(SpecialistValidationError)
        updated = update_emergency_for_specialist(log_id, payload)
    except SpecialistValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400
    except SpecialistNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify({"emergency_log": updated}), 200


@specialist_bp.get("/reports/export")
@role_required("spesialis")
def export_report():
    try:
        csv_body = export_mental_health_report_csv(risk_status=request.args.get("risk_status"))
    except SpecialistValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400

    return Response(
        csv_body,
        status=200,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="jeda-mental-health-report.csv"'},
    )
