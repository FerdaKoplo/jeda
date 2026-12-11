"""Service layer for academic agenda, sleep logs, and coping routine management."""

import re
import uuid
from datetime import UTC, date, datetime, time, timedelta

from ..extensions import db
from ..models.routine import Routine, RoutineStatus

VALID_CATEGORIES = {"academic", "sleep", "activity", "personal", "other"}
DEFAULT_COPING_BY_CATEGORY = {
    "academic": "Pomodoro",
    "sleep": "Latihan Nafas",
    "activity": "Latihan Nafas",
    "personal": "Latihan Nafas",
    "other": "Latihan Nafas",
}
ADEQUATE_SLEEP_MINUTES = 420  # 7 hours
MAX_TITLE_LENGTH = 200
MAX_COPING_LENGTH = 120
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")


class RoutineValidationError(ValueError):
    """Raised when routine input fields fail validation."""


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes (e.g. from SQLite) to UTC-aware datetimes."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def parse_iso_datetime(value: object, field_name: str) -> datetime:
    """Parse an ISO-8601 timestamp string and normalize it to UTC."""
    if not isinstance(value, str) or not value.strip():
        raise RoutineValidationError(f"{field_name} must be a valid ISO-8601 datetime.")
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise RoutineValidationError(f"{field_name} must be a valid ISO-8601 datetime.") from exc

    return _ensure_utc(parsed)


def _parse_date_filter(date_filter: str) -> date:
    """Strictly validate a YYYY-MM-DD calendar date string."""
    cleaned = date_filter.strip()
    if not DATE_PATTERN.fullmatch(cleaned):
        raise RoutineValidationError("date must use YYYY-MM-DD format.")
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise RoutineValidationError("date must use YYYY-MM-DD format.") from exc


def _parse_month_filter(month_filter: str) -> tuple[datetime, datetime]:
    """Strictly validate a YYYY-MM calendar month string and return UTC bounds."""
    cleaned = month_filter.strip()
    if not MONTH_PATTERN.fullmatch(cleaned):
        raise RoutineValidationError("month must use YYYY-MM format.")
    year_str, month_str = cleaned.split("-")
    year, month = int(year_str), int(month_str)
    try:
        month_start = datetime(year, month, 1, tzinfo=UTC)
    except ValueError as exc:
        raise RoutineValidationError("month must use YYYY-MM format.") from exc

    next_month = (
        datetime(year + 1, 1, 1, tzinfo=UTC)
        if month == 12
        else datetime(year, month + 1, 1, tzinfo=UTC)
    )
    return month_start, next_month


def validate_category(category: object) -> str:
    """Validate and normalize routine category."""
    if not isinstance(category, str):
        allowed = ", ".join(sorted(VALID_CATEGORIES))
        raise RoutineValidationError(f"category must be one of: {allowed}.")
    normalized = category.strip().lower()
    if normalized not in VALID_CATEGORIES:
        allowed = ", ".join(sorted(VALID_CATEGORIES))
        raise RoutineValidationError(f"category must be one of: {allowed}.")
    return normalized


def validate_status(status_raw: object) -> RoutineStatus:
    """Validate and convert raw status string into RoutineStatus."""
    if not isinstance(status_raw, str):
        allowed = ", ".join(item.value for item in RoutineStatus)
        raise RoutineValidationError(f"status must be one of: {allowed}.")
    try:
        return RoutineStatus(status_raw.strip().lower())
    except ValueError as exc:
        allowed = ", ".join(item.value for item in RoutineStatus)
        raise RoutineValidationError(f"status must be one of: {allowed}.") from exc


def _validate_title(raw_title: object, *, required_message: str) -> str:
    """Validate a non-empty string title within column length limits."""
    if not isinstance(raw_title, str) or not raw_title.strip():
        raise RoutineValidationError(required_message)
    cleaned = raw_title.strip()
    if len(cleaned) > MAX_TITLE_LENGTH:
        raise RoutineValidationError(f"title must be at most {MAX_TITLE_LENGTH} characters.")
    return cleaned


def _validate_optional_text(
    value: object, field_name: str, max_len: int | None = None
) -> str | None:
    """Validate an optional string field (None or stripped string)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise RoutineValidationError(f"{field_name} must be a string.")
    cleaned = value.strip()
    if not cleaned:
        return None
    if max_len is not None and len(cleaned) > max_len:
        raise RoutineValidationError(f"{field_name} must be at most {max_len} characters.")
    return cleaned


def list_routines_for_user(
    user_id: uuid.UUID,
    date_filter: str | None = None,
    month_filter: str | None = None,
    category: str | None = None,
    status: str | None = None,
) -> list[Routine]:
    """Return routines belonging to a user with optional calendar/status filters."""
    if date_filter is not None and month_filter is not None:
        raise RoutineValidationError("Provide either date or month filter, not both.")

    query = Routine.query.filter_by(user_id=user_id)

    if category is not None:
        query = query.filter(Routine.category == validate_category(category))

    if status is not None:
        query = query.filter(Routine.status == validate_status(status))

    if date_filter is not None:
        target = _parse_date_filter(date_filter)
        day_start = datetime.combine(target, time.min, tzinfo=UTC)
        day_end = day_start + timedelta(days=1)
        query = query.filter(Routine.start_time < day_end, Routine.end_time > day_start)
    elif month_filter is not None:
        month_start, next_month = _parse_month_filter(month_filter)
        query = query.filter(Routine.start_time < next_month, Routine.end_time > month_start)

    return query.order_by(Routine.start_time.asc(), Routine.id.asc()).all()


def _resolve_create_window(payload: dict, category: str) -> tuple[datetime, datetime]:
    """Resolve manual calendar start_time/end_time from explicit timestamps or date."""
    has_start = payload.get("start_time") is not None
    has_end = payload.get("end_time") is not None
    has_date = payload.get("date") is not None

    if has_date and (has_start or has_end):
        raise RoutineValidationError("Provide either date or start_time/end_time, not both.")

    if has_date:
        if category == "sleep":
            raise RoutineValidationError("sleep routines require explicit start_time and end_time.")
        raw_date = payload.get("date")
        if not isinstance(raw_date, str):
            raise RoutineValidationError("date must use YYYY-MM-DD format.")
        target = _parse_date_filter(raw_date)
        start_time = datetime.combine(target, time.min, tzinfo=UTC)
        end_time = datetime.combine(target, time.max.replace(microsecond=0), tzinfo=UTC)
        return start_time, end_time

    start_time = parse_iso_datetime(payload.get("start_time"), "start_time")
    if has_end:
        end_time = parse_iso_datetime(payload.get("end_time"), "end_time")
    elif category == "sleep":
        raise RoutineValidationError("sleep routines require explicit start_time and end_time.")
    else:
        end_time = start_time + timedelta(hours=1)

    if end_time <= start_time:
        raise RoutineValidationError("end_time must be after start_time.")
    return start_time, end_time


def create_routine_for_user(user_id: uuid.UUID, payload: dict) -> Routine:
    """Validate payload and create a new manual calendar or routine item for the user."""
    category = validate_category(payload.get("category"))
    title = _validate_title(payload.get("title"), required_message="title is required.")
    description = _validate_optional_text(payload.get("description"), "description")
    start_time, end_time = _resolve_create_window(payload, category)

    status = RoutineStatus.PENDING
    if payload.get("status") is not None:
        status = validate_status(payload["status"])

    recommended_coping = (
        _validate_optional_text(
            payload.get("recommended_coping"), "recommended_coping", MAX_COPING_LENGTH
        )
        or DEFAULT_COPING_BY_CATEGORY[category]
    )

    routine = Routine(
        user_id=user_id,
        category=category,
        title=title,
        description=description,
        start_time=start_time,
        end_time=end_time,
        status=status,
        recommended_coping=recommended_coping,
    )
    db.session.add(routine)
    db.session.commit()
    return routine


def get_routine_for_user(user_id: uuid.UUID, routine_id: uuid.UUID) -> Routine | None:
    """Fetch a single routine owned by the given user."""
    return Routine.query.filter_by(id=routine_id, user_id=user_id).first()


def update_routine_for_user(
    user_id: uuid.UUID,
    routine_id: uuid.UUID,
    payload: dict,
) -> Routine | None:
    """Update allowed fields on a user's routine."""
    routine = get_routine_for_user(user_id, routine_id)
    if routine is None:
        return None

    new_category = (
        validate_category(payload["category"]) if "category" in payload else routine.category
    )
    new_title = (
        _validate_title(payload.get("title"), required_message="title cannot be empty.")
        if "title" in payload
        else routine.title
    )
    new_description = (
        _validate_optional_text(payload.get("description"), "description")
        if "description" in payload
        else routine.description
    )
    new_start = (
        parse_iso_datetime(payload["start_time"], "start_time")
        if "start_time" in payload
        else _ensure_utc(routine.start_time)
    )
    new_end = (
        parse_iso_datetime(payload["end_time"], "end_time")
        if "end_time" in payload
        else _ensure_utc(routine.end_time)
    )
    if new_end <= new_start:
        raise RoutineValidationError("end_time must be after start_time.")

    new_status = validate_status(payload["status"]) if "status" in payload else routine.status
    new_coping = (
        _validate_optional_text(
            payload.get("recommended_coping"), "recommended_coping", MAX_COPING_LENGTH
        )
        if "recommended_coping" in payload
        else routine.recommended_coping
    )

    routine.category = new_category
    routine.title = new_title
    routine.description = new_description
    routine.start_time = new_start
    routine.end_time = new_end
    routine.status = new_status
    routine.recommended_coping = new_coping

    db.session.commit()
    return routine


def delete_routine_for_user(user_id: uuid.UUID, routine_id: uuid.UUID) -> bool:
    """Delete a routine owned by the given user."""
    routine = get_routine_for_user(user_id, routine_id)
    if routine is None:
        return False

    db.session.delete(routine)
    db.session.commit()
    return True


def build_daily_summary(user_id: uuid.UUID, date_filter: str | None = None) -> dict:
    """Build the daily agenda detail summary including sleep indicator and coping actions."""
    target = (
        _parse_date_filter(date_filter) if date_filter is not None else datetime.now(UTC).date()
    )
    day_start = datetime.combine(target, time.min, tzinfo=UTC)
    day_end = day_start + timedelta(days=1)

    routines = list_routines_for_user(user_id, date_filter=target.isoformat())
    sleep_minutes = 0
    academic_count = 0
    recommended_coping: list[str] = []

    for item in routines:
        item_start = _ensure_utc(item.start_time)
        item_end = _ensure_utc(item.end_time)
        # Attribute sleep duration to the morning/date when the sleep session ended.
        if item.category == "sleep" and day_start <= item_end < day_end:
            duration = int((item_end - item_start).total_seconds() // 60)
            sleep_minutes += max(0, duration)
        if item.category == "academic":
            academic_count += 1
        if item.recommended_coping and item.recommended_coping not in recommended_coping:
            recommended_coping.append(item.recommended_coping)

    if sleep_minutes == 0:
        sleep_adequate = None
        sleep_message = "Belum ada catatan tidur untuk tanggal ini."
    elif sleep_minutes < ADEQUATE_SLEEP_MINUTES:
        sleep_adequate = False
        sleep_message = "Tidurmu Kurang Cukup Semalam!"
    else:
        sleep_adequate = True
        sleep_message = "Tidur kamu sudah mencukupi, pertahankan ya!"

    if academic_count > 0 and not recommended_coping:
        recommended_coping = ["Latihan Nafas", "Pomodoro"]

    return {
        "date": target.isoformat(),
        "sleep_minutes": sleep_minutes,
        "sleep_adequate": sleep_adequate,
        "sleep_message": sleep_message,
        "academic_count": academic_count,
        "total_routines": len(routines),
        "recommended_coping": recommended_coping,
        "routines": [item.to_dict() for item in routines],
    }
