"""Shared pytest fixtures for the JEDA Flask API."""

import pytest
from app import create_app


@pytest.fixture
def app():
    """Create application configured for testing."""
    return create_app("testing")


@pytest.fixture
def client(app):
    """Return Flask test client."""
    return app.test_client()
