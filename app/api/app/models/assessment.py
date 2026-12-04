"""Assessment models matching ERD Tables III.8 - III.9."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db


class DassAnalysis(db.Model):
    """Recorded DASS-21 subscale scores and sentiment label for a chat session."""

    __tablename__ = "dass_analysis"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    depression_score: Mapped[int] = mapped_column(Integer, nullable=False)
    anxiety_score: Mapped[int] = mapped_column(Integer, nullable=False)
    stress_score: Mapped[int] = mapped_column(Integer, nullable=False)
    emotional_label: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    session = relationship("ChatSession", back_populates="dass_analyses")

    def to_dict(self) -> dict:
        """Serialize DASS-21 analysis record."""
        return {
            "id": str(self.id),
            "session_id": str(self.session_id),
            "depression_score": self.depression_score,
            "anxiety_score": self.anxiety_score,
            "stress_score": self.stress_score,
            "emotional_label": self.emotional_label,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class StressPrediction(db.Model):
    """AI stress prediction probability and coping recommendation per user."""

    __tablename__ = "stress_predictions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    predicted_stress_level: Mapped[float] = mapped_column(Float, nullable=False)
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    user = relationship("User", back_populates="stress_predictions")
