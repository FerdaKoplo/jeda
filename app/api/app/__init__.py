"""Application factory for the JEDA Flask API."""

import contextlib
import os

from dotenv import load_dotenv
from flask import Flask, jsonify
from pgvector.psycopg import register_vector
from sqlalchemy import event

from .cli import register_cli_commands
from .config import CONFIG_MAP
from .extensions import cors, db, jwt, migrate
from .routes import register_blueprints


def _register_jwt_handlers() -> None:
    """Return uniform JSON 401 responses for JWT authentication errors."""

    @jwt.unauthorized_loader
    def _missing_token(reason: str):
        return jsonify({"error": "Unauthorized", "message": reason}), 401

    @jwt.invalid_token_loader
    def _invalid_token(reason: str):
        return jsonify({"error": "Unauthorized", "message": reason}), 401

    @jwt.expired_token_loader
    def _expired_token(_jwt_header, _jwt_payload):
        return jsonify({"error": "Unauthorized", "message": "Token has expired."}), 401


def _register_pgvector_listener(app: Flask) -> None:
    """Register pgvector adapter on PostgreSQL DBAPI connections."""
    with app.app_context():
        engine = db.engine
        if engine.dialect.name != "postgresql":
            return

        @event.listens_for(engine, "connect")
        def _on_connect(dbapi_connection, _connection_record):
            with contextlib.suppress(Exception):
                # Extension may not exist yet before the initial migration runs.
                register_vector(dbapi_connection)


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Flask application."""
    load_dotenv()
    app = Flask(__name__)

    env_name = config_name or os.getenv("FLASK_ENV", "development")
    app.config.from_object(CONFIG_MAP.get(env_name, CONFIG_MAP["development"]))

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    cors.init_app(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})

    from . import models  # noqa: F401

    _register_pgvector_listener(app)
    _register_jwt_handlers()
    register_blueprints(app)
    register_cli_commands(app)
    return app
