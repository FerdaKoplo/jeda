"""Specialist dashboard routes boilerplate."""

from flask import Blueprint, jsonify

specialist_bp = Blueprint("specialist", __name__)


@specialist_bp.get("/")
def specialist_placeholder():
    """Placeholder endpoint for specialist dashboard routes."""
    return jsonify({"message": "Specialist endpoints not implemented yet."}), 501
