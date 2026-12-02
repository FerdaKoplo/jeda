"""Authentication routes boilerplate (Google SSO & Specialist login)."""

from flask import Blueprint, jsonify

auth_bp = Blueprint("auth", __name__)


@auth_bp.get("/")
def auth_placeholder():
    """Placeholder endpoint for authentication routes."""
    return jsonify({"message": "Auth endpoints not implemented yet."}), 501
