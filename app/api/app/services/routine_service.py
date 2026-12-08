"""Service layer for academic agenda, sleep logs, and coping routine management."""

import uuid
from datetime import UTC, date, datetime, time, timedelta

from ..extensions import db
from ..models.routine import Routine, RoutineStatus

VALID_CATEGORIES = {"academic", "sleep", "activity"}
DEFAULT_COPING_BY_CATEGORY = {
    "academic": "Pomodoro",
    "sleep": "Latihan Nafas",
    "activity": "Latihan Nafas",
}
ADEQUATE_SLEEP_MINUTES = 420  # 7 hours


class RoutineValidationError(ValueError):
    """Raised when routine input fields fail validation."""


def parse_iso_datetime(value: str, field_name: str) -> datetime:
    """Parse an ISO-8601 timestamp string and normalize it to UTC."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise RoutineValidationError(f"{field_name} must be a valid ISO-8601 datetime.") from exc

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def validate_category(category: str) -> str:
    """Validate and normalize routine category."""
    normalized = (category or "").strip().lower()
    if normalized not in VALID_CATEGORIES:
        allowed = ", ".join(sorted(VALID_CATEGORIES))
        raise RoutineValidationError(f"category must be one of: {allowed}.")
    return normalized


def validate_status(status_raw: str) -> RoutineStatus:
    """Validate and convert raw status string into RoutineStatus."""
    try:
        return RoutineStatus((status_raw or "").strip().lower())
    except ValueError as exc:
        allowed = ", ".join(item.value for item in RoutineStatus)
        raise RoutineValidationError(f"status must be one of: {allowed}.") from exc


def list_routines_for_user(
    user_id: uuid.UUID,
    date_filter: str | None = None,
    month_filter: str | None = None,
    category: str | None = None,
    status: str | None = None,
) -> list[Routine]:
    """Return routines belonging to a user with optional calendar/status filters."""
    query = Routine.query.filter_by(user_id=user_id)

    if category:
        query = query.filter(Routine.category == validate_category(category))

    if status:
        query = query.filter(Routine.status == validate_status(status))

    if date_filter:
        try:
            target = date.fromisoformat(date_filter)
        except ValueError as exc:
            raise RoutineValidationError("date must use YYYY-MM-DD format.") from exc
        day_start = datetime.combine(target, time.min, tzinfo=UTC)
        day_end = day_start + timedelta(days=1)
        query = query.filter(Routine.start_time < day_end, Routine.end_time > day_start)
    elif month_filter:
        try:
            year_str, month_str = month_filter.split("-")
            year, month = int(year_str), int(month_str)
            month_start = datetime(year, month, 1, tzinfo=UTC)
        except (ValueError, TypeError) as exc:
            raise RoutineValidationError("month must use YYYY-MM format.") from exc

        next_month = (
            datetime(year + 1, 1, 1, tzinfo=UTC)
            if month == 12
            else datetime(year, month + 1, 1, tzinfo=UTC)
        )
        query = query.filter(Routine.start_time < next_month, Routine.end_time > month_start)

    return query.order_by(Routine.start_time.asc()).all()


def create_routine_for_user(user_id: uuid.UUID, payload: dict) -> Routine:
    """Validate payload and create a new routine item for the user."""
    category = validate_category(str(payload.get("category") or ""))
    title = (payload.get("title") or "").strip()
    if not title:
        raise RoutineValidationError("title is required.")

    start_raw = payload.get("start_time")
    end_raw = payload.get("end_time")
    if not start_raw or not end_raw:
        raise RoutineValidationError("start_time and end_time are required.")

    start_time = parse_iso_datetime(str(start_raw), "start_time")
    end_time = parse_iso_datetime(str(end_raw), "end_time")
    if end_time <= start_time:
        raise RoutineValidationError("end_time must be after start_time.")

    status = RoutineStatus.PENDING
    if payload.get("status") is not None:
        status = validate_status(str(payload["status"]))

    recommended_coping = (
        payload.get("recommended_coping") or ""
    ).strip() or DEFAULT_COPING_BY_CATEGORY[category]

    routine = Routine(
        user_id=user_id,
        category=category,
        title=title,
        description=payload.get("description"),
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

    if "category" in payload:
        routine.category = validate_category(str(payload["category"]))

    if "title" in payload:
        title = (payload.get("title") or "").strip()
        if not title:
            raise RoutineValidationError("title cannot be empty.")
        routine.title = title

    if "description" in payload:
        routine.description = payload["description"]

    if "start_time" in payload:
        routine.start_time = parse_iso_datetime(str(payload["start_time"]), "start_time")

    if "end_time" in payload:
        routine.end_time = parse_iso_datetime(str(payload["end_time"]), "end_time")

    if routine.end_time <= routine.start_time:
        raise RoutineValidationError("end_time must be after start_time.")

    if "status" in payload:
        routine.status = validate_status(str(payload["status"]))

    if "recommended_coping" in payload:
        routine.recommended_coping = (payload.get("recommended_coping") or "").strip() or None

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
    if date_filter:
        try:
            target = date.fromisoformat(date_filter)
        except ValueError as exc:
            raise RoutineValidationError("date must use YYYY-MM-DD format.") from exc
    else:
        target = datetime.now(UTC).date()

    routines = list_routines_for_user(user_id, date_filter=target.isoformat())
    sleep_minutes = 0
    academic_count = 0
    recommended_coping: list[str] = []

    for item in routines:
        if item.category == "sleep":
            duration = int((item.end_time - item.start_time).total_seconds() // 60)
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
        "recommended_coping": recommended_coping,
        "routines": [item.to_dict() for item in routines],
    }
