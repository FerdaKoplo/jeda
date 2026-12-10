"""Service layer for relaxation audio ambience, coping presets, and session logs."""

import uuid
from copy import deepcopy

from sqlalchemy import func

from ..extensions import db
from ..models.user import User
from ..models.wellness import RelaxationLog

MAX_FIELD_LENGTH = 120
MAX_DURATION_SECONDS = 86400  # 24 hours

AMBIENCE_OPTIONS: tuple[dict[str, str], ...] = (
    {"id": "rain", "label": "Hujan", "asset": "assets/audio/ambience_rain.mp3"},
    {"id": "cafe", "label": "Kafe", "asset": "assets/audio/ambience_cafe.mp3"},
    {"id": "wind", "label": "Angin", "asset": "assets/audio/ambience_wind.mp3"},
)

AUDIO_TRACKS: tuple[dict[str, str | int], ...] = (
    {
        "id": "wind_lofi",
        "title": "Suara Angin & Lo-fi",
        "ambience_id": "wind",
        "duration_seconds": 300,
        "asset": "assets/audio/track_wind_lofi.mp3",
    },
    {
        "id": "rain_lofi",
        "title": "Hujan Tenang & Lo-fi",
        "ambience_id": "rain",
        "duration_seconds": 300,
        "asset": "assets/audio/track_rain_lofi.mp3",
    },
    {
        "id": "cafe_acoustic",
        "title": "Kafe Fokus & Akustik",
        "ambience_id": "cafe",
        "duration_seconds": 300,
        "asset": "assets/audio/track_cafe_acoustic.mp3",
    },
)

COPING_TECHNIQUES: tuple[dict[str, object], ...] = (
    {
        "id": "breathing",
        "label": "Latihan Nafas",
        "default_duration_seconds": 180,
        "phases": [
            {"label": "Tarik nafas", "seconds": 6},
            {"label": "Tahan nafas", "seconds": 3},
            {"label": "Hembuskan", "seconds": 6},
        ],
    },
    {
        "id": "pomodoro",
        "label": "Pomodoro",
        "default_duration_seconds": 1500,
        "focus_seconds": 1500,
        "break_seconds": 300,
    },
    {
        "id": "grounding",
        "label": "Grounding 5-4-3-2-1",
        "default_duration_seconds": 180,
    },
    {
        "id": "audio_relaxation",
        "label": "Relaksasi Audio",
        "default_duration_seconds": 600,
    },
)


class RelaxationValidationError(ValueError):
    """Raised when relaxation request parameters or payload fail validation."""


class RelaxationNotFoundError(LookupError):
    """Raised when a relaxation log or user does not exist."""


def get_relaxation_options() -> dict:
    """Return defensive copies of supported ambience sounds, tracks, and coping techniques."""
    return {
        "ambience_options": deepcopy(list(AMBIENCE_OPTIONS)),
        "audio_tracks": deepcopy(list(AUDIO_TRACKS)),
        "coping_techniques": deepcopy(list(COPING_TECHNIQUES)),
    }


def _validate_required_name(raw_value: object, field_name: str) -> str:
    """Validate a required non-empty string field within column length limits."""
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise RelaxationValidationError(f"{field_name} is required.")
    cleaned = raw_value.strip()
    if len(cleaned) > MAX_FIELD_LENGTH:
        raise RelaxationValidationError(
            f"{field_name} must be at most {MAX_FIELD_LENGTH} characters."
        )
    return cleaned


def _validate_optional_name(raw_value: object, field_name: str) -> str | None:
    """Validate an optional string field within column length limits."""
    if raw_value is None:
        return None
    if not isinstance(raw_value, str):
        raise RelaxationValidationError(f"{field_name} must be a string.")
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_FIELD_LENGTH:
        raise RelaxationValidationError(
            f"{field_name} must be at most {MAX_FIELD_LENGTH} characters."
        )
    return cleaned


def _validate_duration_seconds(raw_value: object, *, allow_none: bool = True) -> int:
    """Validate non-boolean integer duration within [0, 86400]."""
    if raw_value is None:
        if allow_none:
            return 0
        raise RelaxationValidationError("duration_seconds must be an integer.")
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        raise RelaxationValidationError("duration_seconds must be an integer.")
    if raw_value < 0 or raw_value > MAX_DURATION_SECONDS:
        raise RelaxationValidationError(
            f"duration_seconds must be between 0 and {MAX_DURATION_SECONDS}."
        )
    return raw_value


def create_relaxation_log(user_id: uuid.UUID, payload: dict) -> RelaxationLog:
    """Validate payload and persist a relaxation or coping session log."""
    user = db.session.get(User, user_id)
    if user is None:
        raise RelaxationNotFoundError("User not found.")

    technique_name = _validate_required_name(payload.get("technique_name"), "technique_name")
    ambience_audio = _validate_optional_name(payload.get("ambience_audio"), "ambience_audio")
    track_audio = _validate_optional_name(payload.get("track_audio"), "track_audio")
    duration_seconds = _validate_duration_seconds(payload.get("duration_seconds"))

    log = RelaxationLog(
        user_id=user_id,
        technique_name=technique_name,
        ambience_audio=ambience_audio,
        track_audio=track_audio,
        duration_seconds=duration_seconds,
    )
    db.session.add(log)
    db.session.commit()
    return log


def update_relaxation_log(
    user_id: uuid.UUID,
    log_id: uuid.UUID,
    payload: dict,
) -> RelaxationLog:
    """Update duration or selected audio on an existing user-owned relaxation log."""
    log = RelaxationLog.query.filter_by(id=log_id, user_id=user_id).first()
    if log is None:
        raise RelaxationNotFoundError("Relaxation log not found.")

    new_technique = (
        _validate_required_name(payload.get("technique_name"), "technique_name")
        if "technique_name" in payload
        else log.technique_name
    )
    new_ambience = (
        _validate_optional_name(payload.get("ambience_audio"), "ambience_audio")
        if "ambience_audio" in payload
        else log.ambience_audio
    )
    new_track = (
        _validate_optional_name(payload.get("track_audio"), "track_audio")
        if "track_audio" in payload
        else log.track_audio
    )
    new_duration = (
        _validate_duration_seconds(payload.get("duration_seconds"), allow_none=False)
        if "duration_seconds" in payload
        else log.duration_seconds
    )

    log.technique_name = new_technique
    log.ambience_audio = new_ambience
    log.track_audio = new_track
    log.duration_seconds = new_duration

    db.session.commit()
    return log


def list_relaxation_logs(
    user_id: uuid.UUID,
    technique: str | None = None,
    limit: int = 20,
) -> list[RelaxationLog]:
    """List relaxation logs for a student ordered newest first."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
        raise RelaxationValidationError("limit must be between 1 and 100.")

    query = RelaxationLog.query.filter_by(user_id=user_id)
    if technique is not None:
        cleaned = technique.strip().lower()
        if not cleaned:
            raise RelaxationValidationError("technique filter cannot be empty.")
        query = query.filter(func.lower(RelaxationLog.technique_name) == cleaned)

    return (
        query.order_by(RelaxationLog.accessed_at.desc(), RelaxationLog.id.desc()).limit(limit).all()
    )


def get_relaxation_summary(user_id: uuid.UUID) -> dict:
    """Compute aggregate relaxation usage summary for a student."""
    logs = (
        RelaxationLog.query.filter_by(user_id=user_id)
        .order_by(RelaxationLog.accessed_at.desc(), RelaxationLog.id.desc())
        .all()
    )
    total_sessions = len(logs)
    total_seconds = sum(max(0, item.duration_seconds) for item in logs)

    technique_counts: dict[str, int] = {}
    ambience_counts: dict[str, int] = {}
    for item in logs:
        technique_counts[item.technique_name] = technique_counts.get(item.technique_name, 0) + 1
        if item.ambience_audio:
            ambience_counts[item.ambience_audio] = ambience_counts.get(item.ambience_audio, 0) + 1

    top_technique = (
        max(technique_counts, key=lambda name: technique_counts[name]) if technique_counts else None
    )
    top_ambience = (
        max(ambience_counts, key=lambda name: ambience_counts[name]) if ambience_counts else None
    )

    return {
        "total_sessions": total_sessions,
        "total_duration_seconds": total_seconds,
        "favorite_technique": top_technique,
        "favorite_ambience": top_ambience,
    }
