"""Chat models matching ERD Tables III.5 - III.7."""

import enum
import uuid
from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, Text, Uuid, func
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db

EMBEDDING_DIMENSION = 768


@compiles(Vector, "sqlite")
def _compile_vector_sqlite(_element, _compiler, **_kwargs) -> str:
    """Allow schema creation in SQLite test environments."""
    return "BLOB"


class MediaSource(str, enum.Enum):
    """Input source for chat messages."""

    TEXT = "text"
    VOICE_TRANSCRIPT = "voice_transcript"


class ChatSession(db.Model):
    """Conversation session between a student and Shirley."""

    __tablename__ = "chat_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="chat_sessions")
    messages = relationship(
        "Message", back_populates="session", cascade="all, delete-orphan"
    )
    dass_analyses = relationship(
        "DassAnalysis", back_populates="session", cascade="all, delete-orphan"
    )


class Message(db.Model):
    """Individual user or Shirley chat message."""

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    sender: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    media_type: Mapped[MediaSource] = mapped_column(
        Enum(
            MediaSource,
            name="media_source",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=MediaSource.TEXT,
        server_default=MediaSource.TEXT.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    session = relationship("ChatSession", back_populates="messages")
    embedding_record = relationship(
        "MessageEmbedding",
        back_populates="message",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def to_dict(self) -> dict:
        """Serialize chat message."""
        return {
            "id": str(self.id),
            "session_id": str(self.session_id),
            "sender": self.sender,
            "content": self.content,
            "media_type": self.media_type.value,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class MessageEmbedding(db.Model):
    """Vector embedding storage for persistent AI conversational memory."""

    __tablename__ = "message_embeddings"
    __table_args__ = (
        Index(
            "ix_message_embeddings_embedding_cosine",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    message_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    embedding: Mapped[list[float]] = mapped_column(
        Vector(EMBEDDING_DIMENSION), nullable=False
    )

    message = relationship("Message", back_populates="embedding_record")
