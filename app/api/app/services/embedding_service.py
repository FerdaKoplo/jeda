"""Vector storage and cosine similarity search service powered by pgvector."""

import uuid

from ..extensions import db
from ..models.chat import (
    EMBEDDING_DIMENSION,
    ChatSession,
    Message,
    MessageEmbedding,
)


def store_message_embedding(
    message_id: uuid.UUID,
    embedding: list[float],
    commit: bool = False,
) -> MessageEmbedding:
    """Persist a 768-dimensional embedding vector for a chat message."""
    if len(embedding) != EMBEDDING_DIMENSION:
        raise ValueError(
            f"Expected {EMBEDDING_DIMENSION}-dimensional embedding, got {len(embedding)}."
        )

    record = MessageEmbedding(message_id=message_id, embedding=embedding)
    db.session.add(record)
    if commit:
        db.session.commit()
    return record


def search_similar_messages(
    user_id: uuid.UUID,
    query_embedding: list[float],
    limit: int = 5,
    exclude_session_id: uuid.UUID | None = None,
) -> list[tuple[Message, float]]:
    """Retrieve the closest historical messages for a single user by cosine distance."""
    if len(query_embedding) != EMBEDDING_DIMENSION:
        raise ValueError(
            f"Expected {EMBEDDING_DIMENSION}-dimensional embedding, got {len(query_embedding)}."
        )

    distance = MessageEmbedding.embedding.cosine_distance(query_embedding).label(
        "distance"
    )
    query = (
        db.session.query(Message, distance)
        .join(MessageEmbedding, Message.id == MessageEmbedding.message_id)
        .join(ChatSession, Message.session_id == ChatSession.id)
        .filter(ChatSession.user_id == user_id)
    )
    if exclude_session_id is not None:
        query = query.filter(ChatSession.id != exclude_session_id)

    return [(msg, float(dist)) for msg, dist in query.order_by(distance).limit(limit).all()]
