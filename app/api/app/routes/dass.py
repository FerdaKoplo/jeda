"""DASS-21 screening routes boilerplate."""

from flask import Blueprint, jsonify

dass_bp = Blueprint("dass", __name__)


@dass_bp.get("/")
def dass_placeholder():
    """Placeholder endpoint for DASS-21 routes."""
    return jsonify({"message": "DASS-21 endpoints not implemented yet."}), 501
