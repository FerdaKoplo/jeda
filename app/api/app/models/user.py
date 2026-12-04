"""User model matching ERD Table III.3 (users)."""

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db


class UserRole(str, enum.Enum):
    """Supported user roles in JEDA."""

    MAHASISWA = "mahasiswa"
    SPESIALIS = "spesialis"


class RiskStatus(str, enum.Enum):
    """DASS-21 derived student stress risk status."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class User(db.Model):
    """Registered mahasiswa or spesialis account."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    google_id: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    username: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=UserRole.MAHASISWA,
        server_default=UserRole.MAHASISWA.value,
    )
    risk_status: Mapped[RiskStatus] = mapped_column(
        Enum(RiskStatus, name="risk_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=RiskStatus.LOW,
        server_default=RiskStatus.LOW.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    routines = relationship("Routine", back_populates="user", cascade="all, delete-orphan")
    chat_sessions = relationship(
        "ChatSession", back_populates="user", cascade="all, delete-orphan"
    )
    stress_predictions = relationship(
        "StressPrediction", back_populates="user", cascade="all, delete-orphan"
    )
    relaxation_logs = relationship(
        "RelaxationLog", back_populates="user", cascade="all, delete-orphan"
    )
    emergency_logs = relationship(
        "EmergencyLog", back_populates="user", cascade="all, delete-orphan"
    )

    def to_dict(self) -> dict:
        """Serialize non-sensitive user fields."""
        return {
            "id": str(self.id),
            "email": self.email,
            "username": self.username,
            "role": self.role.value,
            "risk_status": self.risk_status.value,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
