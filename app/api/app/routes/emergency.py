"""Emergency / Panic Button routes boilerplate."""

from flask import Blueprint, jsonify

emergency_bp = Blueprint("emergency", __name__)


@emergency_bp.get("/")
def emergency_placeholder():
    """Placeholder endpoint for emergency SOS routes."""
    return jsonify({"message": "Emergency endpoints not implemented yet."}), 501
