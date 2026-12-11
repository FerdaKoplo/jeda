"""Service layer for Emergency / Panic Button contacts and SOS incident logs."""

import uuid
from copy import deepcopy

from ..extensions import db
from ..models.user import User
from ..models.wellness import EmergencyLog, EmergencyStatus

EMERGENCY_CONTACTS: tuple[dict[str, str], ...] = (
    {
        "id": "telu_surabaya_counseling",
        "name": "Layanan Konseling Telkom University Surabaya",
        "phone": "+62318280800",
        "dial_uri": "tel:+62318280800",
        "category": "campus_counseling",
        "available_hours": "Senin–Jumat, 08:00–16:00 WIB",
        "description": "Unit layanan konseling dan pendampingan mahasiswa Telkom University Surabaya.",
    },
    {
        "id": "sejiwa_119",
        "name": "Layanan SEJIWA (Kemenkes RI)",
        "phone": "119",
        "dial_uri": "tel:119",
        "category": "national_hotline",
        "available_hours": "24 Jam",
        "description": "Layanan konseling psikologis dan krisis darurat nasional (ekstensi 8).",
    },
    {
        "id": "darurat_nasional_112",
        "name": "Panggilan Darurat Nasional",
        "phone": "112",
        "dial_uri": "tel:112",
        "category": "national_emergency",
        "available_hours": "24 Jam",
        "description": "Nomor layanan darurat terpadu Indonesia untuk kondisi gawat darurat.",
    },
)


class EmergencyValidationError(ValueError):
    """Raised when emergency query parameters fail validation."""


class EmergencyNotFoundError(LookupError):
    """Raised when a requested emergency log or user does not exist."""


def get_emergency_contacts() -> list[dict[str, str]]:
    """Return defensive copies of campus counseling and national crisis hotline contacts."""
    return deepcopy(list(EMERGENCY_CONTACTS))


def _validate_status_filter(raw_status: object) -> EmergencyStatus:
    """Validate optional emergency status filter ('pending' or 'resolved')."""
    if not isinstance(raw_status, str) or not raw_status.strip():
        allowed = ", ".join(item.value for item in EmergencyStatus)
        raise EmergencyValidationError(f"status must be one of: {allowed}.")
    try:
        return EmergencyStatus(raw_status.strip().lower())
    except ValueError as exc:
        allowed = ", ".join(item.value for item in EmergencyStatus)
        raise EmergencyValidationError(f"status must be one of: {allowed}.") from exc


def _validate_limit(limit: object) -> int:
    """Validate non-boolean integer pagination limit within [1, 100]."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
        raise EmergencyValidationError("limit must be between 1 and 100.")
    return limit


def trigger_panic_button(user_id: uuid.UUID) -> tuple[EmergencyLog, list[dict[str, str]]]:
    """Record an SOS / Panic Button trigger and return dialer-ready emergency contacts."""
    user = db.session.get(User, user_id)
    if user is None:
        raise EmergencyNotFoundError("User not found.")

    log = EmergencyLog(user_id=user_id, status=EmergencyStatus.PENDING)
    db.session.add(log)
    db.session.commit()
    return log, get_emergency_contacts()


def list_emergency_logs(
    user_id: uuid.UUID,
    status: str | None = None,
    limit: int = 20,
) -> list[EmergencyLog]:
    """List emergency logs for a student ordered newest first."""
    bounded = _validate_limit(limit)
    query = EmergencyLog.query.filter_by(user_id=user_id)

    if status is not None:
        query = query.filter(EmergencyLog.status == _validate_status_filter(status))

    return (
        query.order_by(EmergencyLog.triggered_at.desc(), EmergencyLog.id.desc())
        .limit(bounded)
        .all()
    )


def get_emergency_log_for_user(
    user_id: uuid.UUID,
    log_id: uuid.UUID,
) -> EmergencyLog:
    """Fetch a single emergency log owned by the authenticated student."""
    log = EmergencyLog.query.filter_by(id=log_id, user_id=user_id).first()
    if log is None:
        raise EmergencyNotFoundError("Emergency log not found.")
    return log
