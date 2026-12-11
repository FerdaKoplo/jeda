"""Authentication service for Mahasiswa (Google Auth) and Spesialis (credentials)."""

import re

from flask import current_app
from flask_jwt_extended import create_access_token, create_refresh_token
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db
from ..models.user import User, UserRole


def verify_google_id_token(token: str) -> dict:
    """Verify a Google OAuth ID token and return its decoded claims."""
    client_id = current_app.config.get("GOOGLE_CLIENT_ID")
    if not client_id:
        raise ValueError("GOOGLE_CLIENT_ID is not configured.")

    claims = id_token.verify_oauth2_token(token, google_requests.Request(), client_id)
    if not claims.get("email_verified", False):
        raise ValueError("Google account email is not verified.")
    if not claims.get("sub") or not claims.get("email"):
        raise ValueError("Google token is missing required identity claims.")
    return dict(claims)


def issue_tokens(user: User) -> dict[str, str]:
    """Generate JWT access and refresh tokens containing user role claims."""
    claims = {"role": user.role.value, "email": user.email}
    identity = str(user.id)
    return {
        "access_token": create_access_token(identity=identity, additional_claims=claims),
        "refresh_token": create_refresh_token(identity=identity, additional_claims=claims),
    }


def _generate_unique_username(seed: str) -> str:
    """Build a unique username slug derived from a display name or email prefix."""
    cleaned = re.sub(r"[^a-z0-9_]+", "_", seed.lower()).strip("_") or "student"
    base = cleaned[:80]
    candidate = base
    suffix = 1
    while User.query.filter_by(username=candidate).first() is not None:
        candidate = f"{base[:72]}_{suffix}"
        suffix += 1
    return candidate


def authenticate_mahasiswa_google(token: str) -> tuple[User, dict[str, str]]:
    """Authenticate or register a student using a verified Google OAuth ID token."""
    claims = verify_google_id_token(token)
    google_sub = claims["sub"]
    email = claims["email"].lower()
    display_name = claims.get("name") or email.split("@")[0]

    user = User.query.filter((User.google_id == google_sub) | (User.email == email)).first()

    if user is not None:
        if user.role != UserRole.MAHASISWA:
            raise PermissionError("Specialist accounts must sign in with credentials.")
        if user.google_id is None:
            user.google_id = google_sub
            db.session.commit()
    else:
        user = User(
            google_id=google_sub,
            email=email,
            username=_generate_unique_username(display_name),
            role=UserRole.MAHASISWA,
        )
        db.session.add(user)
        db.session.commit()

    return user, issue_tokens(user)


def create_spesialis(email: str, username: str, password: str) -> User:
    """Create a campus specialist account with a hashed password."""
    normalized_email = email.strip().lower()
    user = User(
        email=normalized_email,
        username=username.strip(),
        password_hash=generate_password_hash(password),
        role=UserRole.SPESIALIS,
    )
    db.session.add(user)
    db.session.commit()
    return user


def authenticate_spesialis(email: str, password: str) -> tuple[User, dict[str, str]] | None:
    """Verify specialist email/password credentials and return user with JWT tokens."""
    normalized_email = email.strip().lower()
    user = User.query.filter_by(email=normalized_email, role=UserRole.SPESIALIS).first()
    if user is None or not user.password_hash:
        return None
    if not check_password_hash(user.password_hash, password):
        return None

    return user, issue_tokens(user)
