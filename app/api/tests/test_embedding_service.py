"""Unit tests for pgvector embedding service validation."""

import uuid

import pytest
from app.services.embedding_service import (
    search_similar_messages,
    store_message_embedding,
)


def test_store_message_embedding_rejects_wrong_dimension(app):
    """Ensure embeddings with unexpected dimensions are rejected."""
    with app.app_context():
        with pytest.raises(ValueError, match="768-dimensional"):
            store_message_embedding(uuid.uuid4(), [0.1, 0.2, 0.3])


def test_search_similar_messages_rejects_wrong_dimension(app):
    """Ensure similarity search rejects non-768-dimensional query vectors."""
    with app.app_context():
        with pytest.raises(ValueError, match="768-dimensional"):
            search_similar_messages(uuid.uuid4(), [0.1] * 10)
