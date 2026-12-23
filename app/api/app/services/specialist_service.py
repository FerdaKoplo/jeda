"""Service layer for Specialist dashboard statistics, triage, and CSV reporting."""

import csv
import io
import uuid
from dataclasses import dataclass

from sqlalchemy import case, func

from ..extensions import db
from ..models.assessment import DassAnalysis, StressAssessment
from ..models.chat import ChatSession
from ..models.user import RiskStatus, User, UserRole
from ..models.wellness import EmergencyLog, EmergencyStatus, RelaxationLog

MAX_SPECIALIST_NOTE_LENGTH = 2000
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class SpecialistValidationError(ValueError):
    """Raised when specialist query parameters or update payloads fail validation."""


class SpecialistNotFoundError(LookupError):
    """Raised when a requested emergency log does not exist."""


@dataclass(frozen=True)
class StudentMonitoringSummary:
    """Enriched student monitoring snapshot for specialist dashboard and CSV export."""

    user: User
    latest_dass: DassAnalysis | None
    latest_assessment: StressAssessment | None
    pending_emergencies: int
    total_emergencies: int


def _validate_limit(limit: object) -> int:
    """Validate non-boolean integer pagination limit within [1, 100]."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
        raise SpecialistValidationError("limit must be between 1 and 100.")
    return limit


def _validate_risk_status(raw_risk: object) -> RiskStatus:
    """Validate risk_status filter ('low', 'moderate', or 'high')."""
    if not isinstance(raw_risk, str) or not raw_risk.strip():
        allowed = ", ".join(item.value for item in RiskStatus)
        raise SpecialistValidationError(f"risk_status must be one of: {allowed}.")
    try:
        return RiskStatus(raw_risk.strip().lower())
    except ValueError as exc:
        allowed = ", ".join(item.value for item in RiskStatus)
        raise SpecialistValidationError(f"risk_status must be one of: {allowed}.") from exc


def _validate_emergency_status(raw_status: object) -> EmergencyStatus:
    """Validate emergency status ('pending' or 'resolved')."""
    if not isinstance(raw_status, str) or not raw_status.strip():
        allowed = ", ".join(item.value for item in EmergencyStatus)
        raise SpecialistValidationError(f"status must be one of: {allowed}.")
    try:
        return EmergencyStatus(raw_status.strip().lower())
    except ValueError as exc:
        allowed = ", ".join(item.value for item in EmergencyStatus)
        raise SpecialistValidationError(f"status must be one of: {allowed}.") from exc


def _validate_specialist_note(raw_note: object) -> str | None:
    """Validate optional follow-up note (`None` to clear, or 1..2000 trimmed chars)."""
    if raw_note is None:
        return None
    if not isinstance(raw_note, str):
        raise SpecialistValidationError("specialist_note must be a string or null.")
    cleaned = raw_note.strip()
    if not cleaned:
        raise SpecialistValidationError("specialist_note cannot be empty; pass null to clear it.")
    if len(cleaned) > MAX_SPECIALIST_NOTE_LENGTH:
        raise SpecialistValidationError(
            f"specialist_note must not exceed {MAX_SPECIALIST_NOTE_LENGTH} characters."
        )
    return cleaned


def _risk_priority_order():
    """Sort high-risk students first, then moderate, then low."""
    return case(
        (User.risk_status == RiskStatus.HIGH, 0),
        (User.risk_status == RiskStatus.MODERATE, 1),
        else_=2,
    )


def _enrich_students(students: list[User]) -> list[StudentMonitoringSummary]:
    """Batch-load latest DASS-21 analysis, stress index, and SOS counts without N+1 queries."""
    if not students:
        return []

    student_ids = [student.id for student in students]

    latest_dass_by_user: dict[uuid.UUID, DassAnalysis] = {}
    dass_rows = (
        db.session.query(DassAnalysis, ChatSession.user_id)
        .join(ChatSession, DassAnalysis.session_id == ChatSession.id)
        .filter(ChatSession.user_id.in_(student_ids))
        .order_by(DassAnalysis.created_at.desc(), DassAnalysis.id.desc())
        .all()
    )
    for analysis, user_id in dass_rows:
        latest_dass_by_user.setdefault(user_id, analysis)

    latest_assessment_by_user: dict[uuid.UUID, StressAssessment] = {}
    assessment_rows = (
        StressAssessment.query.filter(StressAssessment.user_id.in_(student_ids))
        .order_by(StressAssessment.created_at.desc(), StressAssessment.id.desc())
        .all()
    )
    for assessment in assessment_rows:
        latest_assessment_by_user.setdefault(assessment.user_id, assessment)

    pending_counts: dict[uuid.UUID, int] = {}
    total_counts: dict[uuid.UUID, int] = {}
    emergency_rows = (
        db.session.query(EmergencyLog.user_id, EmergencyLog.status, func.count(EmergencyLog.id))
        .filter(EmergencyLog.user_id.in_(student_ids))
        .group_by(EmergencyLog.user_id, EmergencyLog.status)
        .all()
    )
    for user_id, status, count in emergency_rows:
        int_count = int(count)
        total_counts[user_id] = total_counts.get(user_id, 0) + int_count
        if status == EmergencyStatus.PENDING:
            pending_counts[user_id] = pending_counts.get(user_id, 0) + int_count

    return [
        StudentMonitoringSummary(
            user=student,
            latest_dass=latest_dass_by_user.get(student.id),
            latest_assessment=latest_assessment_by_user.get(student.id),
            pending_emergencies=pending_counts.get(student.id, 0),
            total_emergencies=total_counts.get(student.id, 0),
        )
        for student in students
    ]


def _serialize_student_summary(summary: StudentMonitoringSummary) -> dict:
    """Serialize student monitoring summary cleanly for specialist endpoints."""
    latest_dass = summary.latest_dass
    latest_assessment = summary.latest_assessment
    return {
        "id": str(summary.user.id),
        "username": summary.user.username,
        "email": summary.user.email,
        "risk_status": summary.user.risk_status.value,
        "created_at": summary.user.created_at.isoformat() if summary.user.created_at else None,
        "latest_stress_index": latest_assessment.stress_index if latest_assessment else None,
        "latest_dass": latest_dass.to_dict() if latest_dass else None,
        "pending_emergency_count": summary.pending_emergencies,
        "total_emergency_count": summary.total_emergencies,
    }


def _serialize_emergency_with_student(log: EmergencyLog, student: User) -> dict:
    """Serialize an emergency incident together with non-sensitive student info."""
    data = log.to_dict()
    data["student"] = {
        "id": str(student.id),
        "username": student.username,
        "email": student.email,
        "risk_status": student.risk_status.value,
    }
    return data


def _sanitize_csv_cell(value: object) -> str:
    """Prevent spreadsheet formula injection while stringifying CSV field values."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(CSV_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def get_specialist_stats() -> dict:
    """Return anonymized aggregate mental-health statistics across all mahasiswa accounts."""
    risk_distribution = {status.value: 0 for status in RiskStatus}
    student_counts = (
        db.session.query(User.risk_status, func.count(User.id))
        .filter(User.role == UserRole.MAHASISWA)
        .group_by(User.risk_status)
        .all()
    )
    for risk_status, count in student_counts:
        risk_distribution[risk_status.value] = int(count)

    total_students = sum(risk_distribution.values())
    high_risk_pct = (
        round((risk_distribution[RiskStatus.HIGH.value] / total_students) * 100, 1)
        if total_students > 0
        else 0.0
    )

    dass_agg = db.session.query(
        func.count(DassAnalysis.id),
        func.avg(DassAnalysis.depression_score),
        func.avg(DassAnalysis.anxiety_score),
        func.avg(DassAnalysis.stress_score),
    ).one()
    total_evaluations = int(dass_agg[0] or 0)
    avg_depression = round(float(dass_agg[1]), 2) if dass_agg[1] is not None else 0.0
    avg_anxiety = round(float(dass_agg[2]), 2) if dass_agg[2] is not None else 0.0
    avg_stress = round(float(dass_agg[3]), 2) if dass_agg[3] is not None else 0.0

    avg_stress_index_raw = db.session.query(func.avg(StressAssessment.stress_index)).scalar()
    avg_stress_index = (
        round(float(avg_stress_index_raw), 2) if avg_stress_index_raw is not None else 0.0
    )

    emergency_counts = {status.value: 0 for status in EmergencyStatus}
    emergency_rows = (
        db.session.query(EmergencyLog.status, func.count(EmergencyLog.id))
        .group_by(EmergencyLog.status)
        .all()
    )
    for status, count in emergency_rows:
        emergency_counts[status.value] = int(count)

    relaxation_agg = db.session.query(
        func.count(RelaxationLog.id),
        func.coalesce(func.sum(RelaxationLog.duration_seconds), 0),
    ).one()

    return {
        "total_students": total_students,
        "high_risk_percentage": high_risk_pct,
        "risk_distribution": risk_distribution,
        "dass_evaluations": {
            "total": total_evaluations,
            "average_depression_score": avg_depression,
            "average_anxiety_score": avg_anxiety,
            "average_stress_score": avg_stress,
            "average_stress_index": avg_stress_index,
        },
        "emergencies": {
            "total": sum(emergency_counts.values()),
            "pending": emergency_counts[EmergencyStatus.PENDING.value],
            "resolved": emergency_counts[EmergencyStatus.RESOLVED.value],
        },
        "relaxation": {
            "total_sessions": int(relaxation_agg[0] or 0),
            "total_duration_seconds": int(relaxation_agg[1] or 0),
        },
    }


def list_students_for_specialist(
    risk_status: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List mahasiswa accounts sorted highest-risk first with latest DASS-21 metrics."""
    bounded = _validate_limit(limit)
    query = User.query.filter(User.role == UserRole.MAHASISWA)

    if risk_status is not None:
        query = query.filter(User.risk_status == _validate_risk_status(risk_status))

    students = (
        query.order_by(_risk_priority_order(), User.created_at.desc(), User.id.desc())
        .limit(bounded)
        .all()
    )
    summaries = _enrich_students(students)
    return [_serialize_student_summary(summary) for summary in summaries]


def list_emergencies_for_specialist(
    status: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List SOS / Panic Button incidents across students ordered newest first."""
    bounded = _validate_limit(limit)
    query = db.session.query(EmergencyLog, User).join(User, EmergencyLog.user_id == User.id)

    if status is not None:
        query = query.filter(EmergencyLog.status == _validate_emergency_status(status))

    rows = (
        query.order_by(EmergencyLog.triggered_at.desc(), EmergencyLog.id.desc())
        .limit(bounded)
        .all()
    )
    return [_serialize_emergency_with_student(log, student) for log, student in rows]


def update_emergency_for_specialist(log_id: uuid.UUID, payload: dict) -> dict:
    """Update an emergency log's status and/or specialist follow-up note."""
    row = (
        db.session.query(EmergencyLog, User)
        .join(User, EmergencyLog.user_id == User.id)
        .filter(EmergencyLog.id == log_id)
        .first()
    )
    if row is None:
        raise SpecialistNotFoundError("Emergency log not found.")

    log, student = row
    updatable_keys = {"status", "specialist_note"}
    if not any(key in payload for key in updatable_keys):
        raise SpecialistValidationError(
            "Provide at least one field to update: status or specialist_note."
        )

    if "status" in payload:
        log.status = _validate_emergency_status(payload["status"])
    if "specialist_note" in payload:
        log.specialist_note = _validate_specialist_note(payload["specialist_note"])

    db.session.commit()
    return _serialize_emergency_with_student(log, student)


def export_mental_health_report_csv(risk_status: str | None = None) -> str:
    """Generate a UTF-8 CSV recapitulation report of mahasiswa DASS-21 & SOS status."""
    query = User.query.filter(User.role == UserRole.MAHASISWA)
    if risk_status is not None:
        query = query.filter(User.risk_status == _validate_risk_status(risk_status))

    students = query.order_by(_risk_priority_order(), User.created_at.desc(), User.id.desc()).all()
    summaries = _enrich_students(students)

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "student_id",
            "username",
            "email",
            "risk_status",
            "latest_stress_index",
            "depression_score",
            "anxiety_score",
            "stress_score",
            "emotional_label",
            "latest_evaluation_at",
            "pending_emergencies",
            "total_emergencies",
        ]
    )

    for summary in summaries:
        dass = summary.latest_dass
        assessment = summary.latest_assessment
        eval_at = dass.created_at.isoformat() if dass and dass.created_at else ""
        writer.writerow(
            [
                _sanitize_csv_cell(summary.user.id),
                _sanitize_csv_cell(summary.user.username),
                _sanitize_csv_cell(summary.user.email),
                _sanitize_csv_cell(summary.user.risk_status.value),
                _sanitize_csv_cell(assessment.stress_index if assessment else ""),
                _sanitize_csv_cell(dass.depression_score if dass else ""),
                _sanitize_csv_cell(dass.anxiety_score if dass else ""),
                _sanitize_csv_cell(dass.stress_score if dass else ""),
                _sanitize_csv_cell(dass.emotional_label if dass else ""),
                _sanitize_csv_cell(eval_at),
                summary.pending_emergencies,
                summary.total_emergencies,
            ]
        )

    return buffer.getvalue()
