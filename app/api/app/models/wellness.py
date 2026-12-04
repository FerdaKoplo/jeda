"""Wellness models matching ERD Tables III.10 - III.11."""

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db


class EmergencyStatus(str, enum.Enum):
    """Resolution states for triggered panic button incidents."""

    PENDING = "pending"
    RESOLVED = "resolved"


class RelaxationLog(db.Model):
    """Usage log for coping exercises and audio ambience relaxation sessions."""

    __tablename__ = "relaxation_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    technique_name: Mapped[str] = mapped_column(String(120), nullable=False)
    ambience_audio: Mapped[str | None] = mapped_column(String(120), nullable=True)
    track_audio: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    user = relationship("User", back_populates="relaxation_logs")

    def to_dict(self) -> dict:
        """Serialize relaxation log."""
        return {
            "id": str(self.id),
            "user_id": str(self.user_id),
            "technique_name": self.technique_name,
            "ambience_audio": self.ambience_audio,
            "track_audio": self.track_audio,
            "duration_seconds": self.duration_seconds,
            "accessed_at": self.accessed_at.isoformat() if self.accessed_at else None,
        }


class EmergencyLog(db.Model):
    """Audit log for SOS / Panic Button activations."""

    __tablename__ = "emergency_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    status: Mapped[EmergencyStatus] = mapped_column(
        Enum(
            EmergencyStatus,
            name="emergency_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=EmergencyStatus.PENDING,
        server_default=EmergencyStatus.PENDING.value,
    )
    specialist_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    user = relationship("User", back_populates="emergency_logs")

    def to_dict(self) -> dict:
        """Serialize emergency log."""
        return {
            "id": str(self.id),
            "user_id": str(self.user_id),
            "triggered_at": self.triggered_at.isoformat() if self.triggered_at else None,
            "status": self.status.value,
            "specialist_note": self.specialist_note,
        }
