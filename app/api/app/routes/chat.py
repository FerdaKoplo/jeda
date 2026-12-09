"""Chat session and Shirley AI interaction routes for Mahasiswa."""

import uuid

from flask import Blueprint, jsonify, request

from ..services.chat_service import (
    ChatNotFoundError,
    ChatValidationError,
    create_session_for_user,
    end_session_for_user,
    list_messages_for_session,
    list_sessions_for_user,
    send_message_to_shirley,
    serialize_session,
)
from ..utils import get_current_user_id, parse_json_object, role_required

chat_bp = Blueprint("chat", __name__)


def _parse_query_limit(default: str) -> int:
    """Parse integer limit query parameter cleanly."""
    raw = request.args.get("limit", default)
    try:
        return int(raw)
    except ValueError as exc:
        raise ChatValidationError("limit must be an integer.") from exc


@chat_bp.get("/sessions")
@role_required("mahasiswa")
def list_sessions():
    """List chat sessions owned by the authenticated student."""
    try:
        limit = _parse_query_limit("20")
        sessions = list_sessions_for_user(get_current_user_id(), limit=limit)
    except ChatValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400

    return jsonify({"sessions": [serialize_session(item) for item in sessions]}), 200


@chat_bp.post("/sessions")
@role_required("mahasiswa")
def create_session():
    """Start a new conversation session with Shirley."""
    try:
        session = create_session_for_user(get_current_user_id())
    except ChatNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify({"session": serialize_session(session)}), 201


@chat_bp.get("/sessions/<uuid:session_id>/messages")
@role_required("mahasiswa")
def list_messages(session_id: uuid.UUID):
    """Fetch chronological messages inside a student's chat session."""
    try:
        limit = _parse_query_limit("50")
        messages = list_messages_for_session(get_current_user_id(), session_id, limit=limit)
    except ChatValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400
    except ChatNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify({"messages": [item.to_dict() for item in messages]}), 200


@chat_bp.post("/sessions/<uuid:session_id>/messages")
@role_required("mahasiswa")
def send_message(session_id: uuid.UUID):
    """Send a text or voice-transcribed message to Shirley and receive her reply."""
    try:
        payload = parse_json_object(ChatValidationError)
        result = send_message_to_shirley(get_current_user_id(), session_id, payload)
    except ChatValidationError as exc:
        return jsonify({"error": "Bad request", "message": str(exc)}), 400
    except ChatNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify(result), 201


@chat_bp.post("/sessions/<uuid:session_id>/end")
@role_required("mahasiswa")
def end_session(session_id: uuid.UUID):
    """Mark a student's chat session as ended."""
    try:
        session = end_session_for_user(get_current_user_id(), session_id)
    except ChatNotFoundError as exc:
        return jsonify({"error": "Not found", "message": str(exc)}), 404

    return jsonify({"session": serialize_session(session)}), 200
