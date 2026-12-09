"""DASS-21 screening questionnaire, evaluation, and history routes for Mahasiswa."""

from flask import Blueprint, jsonify, request

from ..services.dass_service import (
    DassSessionNotFoundError,
    DassValidationError,
    get_latest_dass_analysis,
    get_questionnaire_payload,
    list_dass_history,
    record_dass_evaluation,
)
from ..utils import get_current_user_id, role_required

dass_bp = Blueprint("dass", __name__)


@dass_bp.get("/questions")
@role_required("mahasiswa")
def get_questions():
    """Return the 21 Indonesian DASS-21 items and answer scale."""
    return jsonify(get_questionnaire_payload()), 200


@dass_bp.post("/evaluate")
@role_required("mahasiswa")
def evaluate_dass():
    """Evaluate 21 DASS-21 responses, update student risk status, and store results."""
    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    elif not isinstance(payload, dict):
        return jsonify({"error": "Bad request", "message": "JSON object body is required."}), 400

    try:
        analysis, prediction, evaluation = record_dass_evaluation(
            user_id=get_current_user_id(),
            raw_answers=payload.get("answers"),
            session_id_raw=payload.get("session_id"),
        )
    except DassValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400
    except DassSessionNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify(
        {
            "analysis": analysis.to_dict(),
            "subscales": {
                "depression": {
                    "score": evaluation.depression.score,
                    "severity": evaluation.depression.severity,
                },
                "anxiety": {
                    "score": evaluation.anxiety.score,
                    "severity": evaluation.anxiety.severity,
                },
                "stress": {
                    "score": evaluation.stress.score,
                    "severity": evaluation.stress.severity,
                },
            },
            "risk_status": evaluation.risk_status.value,
            "predicted_stress_level": prediction.predicted_stress_level,
            "recommendation": evaluation.recommendation,
            "trigger_sos_banner": evaluation.trigger_sos_banner,
        }
    ), 201


@dass_bp.get("/history")
@role_required("mahasiswa")
def dass_history():
    """Return past DASS-21 evaluations for the authenticated student."""
    limit_raw = request.args.get("limit", "20")
    try:
        limit = int(limit_raw)
        rows = list_dass_history(get_current_user_id(), limit=limit)
    except (ValueError, DassValidationError) as exc:
        message = str(exc) if isinstance(exc, DassValidationError) else "limit must be an integer."
        return jsonify({"error": "Bad request", "message": message}), 400

    return jsonify({"history": [row.to_dict() for row in rows]}), 200


@dass_bp.get("/latest")
@role_required("mahasiswa")
def latest_dass():
    """Return the authenticated student's most recent DASS-21 evaluation."""
    latest = get_latest_dass_analysis(get_current_user_id())
    return jsonify({"analysis": latest.to_dict() if latest else None}), 200
