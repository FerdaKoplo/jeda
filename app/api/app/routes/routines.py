"""Agenda and routine routes boilerplate."""

from flask import Blueprint, jsonify

routines_bp = Blueprint("routines", __name__)


@routines_bp.get("/")
def routines_placeholder():
    """Placeholder endpoint for routine/agenda routes."""
    return jsonify({"message": "Routine endpoints not implemented yet."}), 501
