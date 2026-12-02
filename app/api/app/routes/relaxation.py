"""Relaxation and coping routes boilerplate."""

from flask import Blueprint, jsonify

relaxation_bp = Blueprint("relaxation", __name__)


@relaxation_bp.get("/")
def relaxation_placeholder():
    """Placeholder endpoint for relaxation routes."""
    return jsonify({"message": "Relaxation endpoints not implemented yet."}), 501
