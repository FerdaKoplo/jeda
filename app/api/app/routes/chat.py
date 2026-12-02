"""Chat routes boilerplate (Shirley AI text & voice interactions)."""

from flask import Blueprint, jsonify

chat_bp = Blueprint("chat", __name__)


@chat_bp.get("/")
def chat_placeholder():
    """Placeholder endpoint for chat routes."""
    return jsonify({"message": "Chat endpoints not implemented yet."}), 501
