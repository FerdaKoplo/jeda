"""Healthcheck route."""

from flask import Blueprint, jsonify

health_bp = Blueprint("health", __name__)


@health_bp.get("/health")
def health_check():
    """Return basic API liveness status."""
    return jsonify({"status": "ok", "service": "jeda-api"}), 200
