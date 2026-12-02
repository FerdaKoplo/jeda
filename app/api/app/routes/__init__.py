"""Blueprint registration for JEDA API v1."""

from flask import Flask

from .auth import auth_bp
from .chat import chat_bp
from .dass import dass_bp
from .emergency import emergency_bp
from .health import health_bp
from .relaxation import relaxation_bp
from .routines import routines_bp
from .specialist import specialist_bp


def register_blueprints(app: Flask) -> None:
    """Register API v1 blueprints."""
    prefix = "/api/v1"
    app.register_blueprint(health_bp, url_prefix=prefix)
    app.register_blueprint(auth_bp, url_prefix=f"{prefix}/auth")
    app.register_blueprint(chat_bp, url_prefix=f"{prefix}/chat")
    app.register_blueprint(dass_bp, url_prefix=f"{prefix}/dass")
    app.register_blueprint(routines_bp, url_prefix=f"{prefix}/routines")
    app.register_blueprint(relaxation_bp, url_prefix=f"{prefix}/relaxation")
    app.register_blueprint(emergency_bp, url_prefix=f"{prefix}/emergency")
    app.register_blueprint(specialist_bp, url_prefix=f"{prefix}/specialist")
