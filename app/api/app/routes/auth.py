"""Authentication routes for Mahasiswa (Google Auth) and Spesialis."""

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from ..extensions import db
from ..models.user import User
from ..services.auth_service import (
    authenticate_mahasiswa_google,
    authenticate_spesialis,
    issue_tokens,
)
from ..utils import get_current_user_id

auth_bp = Blueprint("auth", __name__)


@auth_bp.post("/google")
def login_google():
    """Authenticate or register a student with a Google OAuth ID token."""
    payload = request.get_json(silent=True) or {}
    token = (payload.get("id_token") or "").strip()
    if not token:
        return jsonify({"error": "Bad request", "message": "id_token is required."}), 400

    try:
        user, tokens = authenticate_mahasiswa_google(token)
    except PermissionError as exc:
        return jsonify({"error": "Forbidden", "message": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": "Unauthorized", "message": str(exc)}), 401
    except Exception:
        return jsonify({"error": "Unauthorized", "message": "Invalid Google ID token."}), 401

    return jsonify({**tokens, "user": user.to_dict()}), 200


@auth_bp.post("/specialist/login")
def login_specialist():
    """Authenticate a campus specialist/psychologist with email and password."""
    payload = request.get_json(silent=True) or {}
    email = (payload.get("email") or "").strip()
    password = payload.get("password") or ""
    if not email or not password:
        return jsonify({"error": "Bad request", "message": "email and password are required."}), 400

    result = authenticate_spesialis(email, password)
    if result is None:
        return jsonify({"error": "Unauthorized", "message": "Invalid credentials."}), 401

    user, tokens = result
    return jsonify({**tokens, "user": user.to_dict()}), 200


@auth_bp.post("/refresh")
@jwt_required(refresh=True)
def refresh_token():
    """Exchange a valid refresh token for a fresh access token."""
    user = db.session.get(User, get_current_user_id())
    if user is None:
        return jsonify({"error": "Not found", "message": "User not found."}), 404

    tokens = issue_tokens(user)
    return jsonify({"access_token": tokens["access_token"]}), 200


@auth_bp.get("/me")
@jwt_required()
def get_current_user():
    """Return the authenticated user's profile."""
    user = db.session.get(User, get_current_user_id())
    if user is None:
        return jsonify({"error": "Not found", "message": "User not found."}), 404
    return jsonify({"user": user.to_dict()}), 200
