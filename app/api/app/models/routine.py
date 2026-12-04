"""Routine / Agenda model matching ERD Table III.4 (routines)."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import BaseModel


class RoutineStatus(str, enum.Enum):
    """Completion states for an agenda or routine item."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    MISSED = "missed"


class Routine(BaseModel):
    """Academic agenda, sleep log, or activity routine with coping recommendation."""

    __tablename__ = "routines"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[RoutineStatus] = mapped_column(
        Enum(
            RoutineStatus,
            name="routine_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=RoutineStatus.PENDING,
        server_default=RoutineStatus.PENDING.value,
    )
    recommended_coping: Mapped[str | None] = mapped_column(String(120), nullable=True)

    user = relationship("User", back_populates="routines")

    def to_dict(self) -> dict:
        """Serialize routine item."""
        return {
            "id": str(self.id),
            "user_id": str(self.user_id),
            "category": self.category,
            "title": self.title,
            "description": self.description,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "status": self.status.value,
            "recommended_coping": self.recommended_coping,
        }
