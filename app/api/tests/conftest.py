"""Shared pytest fixtures for the JEDA Flask API."""

import pytest

from app import create_app
from app.extensions import db


@pytest.fixture
def app():
    """Create application configured for testing with isolated schema."""
    application = create_app("testing")
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    """Return Flask test client."""
    return app.test_client()
