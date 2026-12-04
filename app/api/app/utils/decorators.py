"""Access control decorators for JEDA API routes."""

import uuid
from functools import wraps

from flask import jsonify
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request


def role_required(*allowed_roles: str):
    """Restrict route access to authenticated users with one of the allowed roles."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            verify_jwt_in_request()
            claims = get_jwt()
            if claims.get("role") not in allowed_roles:
                return jsonify(
                    {
                        "error": "Forbidden",
                        "message": "You do not have permission to access this resource.",
                    }
                ), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def get_current_user_id() -> uuid.UUID:
    """Parse the authenticated JWT identity as a UUID."""
    return uuid.UUID(get_jwt_identity())
