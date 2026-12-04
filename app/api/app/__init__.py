"""Application factory for the JEDA Flask API."""

import os

from flask import Flask
from pgvector.psycopg import register_vector
from sqlalchemy import event

from .config import CONFIG_MAP
from .extensions import cors, db, jwt, migrate
from .routes import register_blueprints


def _register_pgvector_listener(app: Flask) -> None:
    """Register pgvector adapter on PostgreSQL DBAPI connections."""
    with app.app_context():
        engine = db.engine
        if engine.dialect.name != "postgresql":
            return

        @event.listens_for(engine, "connect")
        def _on_connect(dbapi_connection, _connection_record):
            try:
                register_vector(dbapi_connection)
            except Exception:
                # Extension may not exist yet before the initial migration runs.
                pass


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)

    env_name = config_name or os.getenv("FLASK_ENV", "development")
    app.config.from_object(CONFIG_MAP.get(env_name, CONFIG_MAP["development"]))

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    cors.init_app(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})

    from . import models  # noqa: F401

    _register_pgvector_listener(app)
    register_blueprints(app)
    return app
