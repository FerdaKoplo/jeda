"""Tests for Specialist dashboard analytics, student risk list, SOS triage, and CSV export."""

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.extensions import db
from app.models.assessment import DassAnalysis, StressAssessment
from app.models.chat import ChatSession
from app.models.user import RiskStatus, User
from app.models.wellness import EmergencyLog, EmergencyStatus, RelaxationLog
from app.services.auth_service import create_spesialis
from app.services.specialist_service import MAX_SPECIALIST_NOTE_LENGTH


def _login_specialist(
    client,
    app,
    email: str = "konselor@telkomuniversity.ac.id",
    username: str = "konselor",
) -> str:
    with app.app_context():
        create_spesialis(email=email, username=username, password="password-123")
    resp = client.post(
        "/api/v1/auth/specialist/login",
        json={"email": email, "password": "password-123"},
    )
    assert resp.status_code == 200
    return resp.get_json()["access_token"]


def _login_student(client, monkeypatch, sub: str, email: str, name: str) -> str:
    monkeypatch.setattr(
        "app.services.auth_service.verify_google_id_token",
        lambda _token: {
            "sub": sub,
            "email": email,
            "name": name,
            "email_verified": True,
        },
    )
    resp = client.post("/api/v1/auth/google", json={"id_token": f"token-{sub}"})
    assert resp.status_code == 200
    return resp.get_json()["access_token"]


def test_specialist_endpoints_require_spesialis_role(client, monkeypatch):
    """Unauthenticated and mahasiswa users are blocked from all specialist endpoints."""
    dummy_id = uuid.uuid4()
    endpoints = [
        ("GET", "/api/v1/specialist/stats"),
        ("GET", "/api/v1/specialist/students"),
        ("GET", "/api/v1/specialist/emergencies"),
        ("PATCH", f"/api/v1/specialist/emergencies/{dummy_id}"),
        ("GET", "/api/v1/specialist/reports/export"),
    ]
    for method, path in endpoints:
        assert client.open(path, method=method).status_code == 401

    student_token = _login_student(
        client, monkeypatch, "sub-stu", "stu@student.telkomuniversity.ac.id", "Student"
    )
    student_headers = {"Authorization": f"Bearer {student_token}"}
    for method, path in endpoints:
        resp = client.open(path, method=method, headers=student_headers)
        assert resp.status_code == 403


def test_specialist_stats_handles_empty_database(client, app):
    """Empty student database returns zeroed aggregate counters without division errors."""
    spec_token = _login_specialist(client, app)
    resp = client.get("/api/v1/specialist/stats", headers={"Authorization": f"Bearer {spec_token}"})
    assert resp.status_code == 200
    assert resp.get_json() == {
        "total_students": 0,
        "high_risk_percentage": 0.0,
        "risk_distribution": {"low": 0, "moderate": 0, "high": 0},
        "dass_evaluations": {
            "total": 0,
            "average_depression_score": 0.0,
            "average_anxiety_score": 0.0,
            "average_stress_score": 0.0,
            "average_stress_index": 0.0,
        },
        "emergencies": {"total": 0, "pending": 0, "resolved": 0},
        "relaxation": {"total_sessions": 0, "total_duration_seconds": 0},
    }


def test_specialist_stats_and_students_prioritization_and_latest_metrics(client, app, monkeypatch):
    """Stats exclude specialists, sort high-risk students first, and pick latest DASS metrics."""
    spec_token = _login_specialist(client, app)
    spec_headers = {"Authorization": f"Bearer {spec_token}"}

    _login_student(client, monkeypatch, "sub-low", "low@student.telkomuniversity.ac.id", "Low User")
    _login_student(client, monkeypatch, "sub-mod", "mod@student.telkomuniversity.ac.id", "Mod User")
    _login_student(
        client, monkeypatch, "sub-high", "high@student.telkomuniversity.ac.id", "High User"
    )

    now = datetime.now(UTC)
    with app.app_context():
        low_user = User.query.filter_by(email="low@student.telkomuniversity.ac.id").one()
        mod_user = User.query.filter_by(email="mod@student.telkomuniversity.ac.id").one()
        high_user = User.query.filter_by(email="high@student.telkomuniversity.ac.id").one()

        low_user.risk_status = RiskStatus.LOW
        mod_user.risk_status = RiskStatus.MODERATE
        high_user.risk_status = RiskStatus.HIGH

        sess_high = ChatSession(user_id=high_user.id)
        db.session.add(sess_high)
        db.session.flush()

        # Older and newer DASS evaluations for high_user; specialist list should show newer one
        db.session.add(
            DassAnalysis(
                session_id=sess_high.id,
                depression_score=10,
                anxiety_score=8,
                stress_score=12,
                emotional_label="mild_strain",
                created_at=now - timedelta(days=2),
            )
        )
        db.session.add(
            DassAnalysis(
                session_id=sess_high.id,
                depression_score=28,
                anxiety_score=16,
                stress_score=26,
                emotional_label="distressed",
                created_at=now - timedelta(hours=1),
            )
        )
        db.session.add(
            StressAssessment(
                user_id=high_user.id,
                stress_index=0.29,
                recommendation="Older advice",
                created_at=now - timedelta(days=2),
            )
        )
        db.session.add(
            StressAssessment(
                user_id=high_user.id,
                stress_index=0.67,
                recommendation="Immediate counselor follow-up",
                created_at=now - timedelta(hours=1),
            )
        )
        db.session.add(
            EmergencyLog(user_id=high_user.id, status=EmergencyStatus.PENDING, triggered_at=now)
        )
        db.session.add(
            EmergencyLog(
                user_id=mod_user.id,
                status=EmergencyStatus.RESOLVED,
                triggered_at=now - timedelta(hours=3),
                specialist_note="Checked in",
            )
        )
        db.session.add(
            RelaxationLog(
                user_id=low_user.id,
                technique_name="Box Breathing",
                duration_seconds=300,
                accessed_at=now,
            )
        )
        db.session.commit()

    stats_resp = client.get("/api/v1/specialist/stats", headers=spec_headers)
    assert stats_resp.status_code == 200
    stats_body = stats_resp.get_json()
    assert stats_body["total_students"] == 3
    assert stats_body["high_risk_percentage"] == 33.3
    assert stats_body["risk_distribution"] == {"low": 1, "moderate": 1, "high": 1}
    assert stats_body["dass_evaluations"]["total"] == 2
    assert stats_body["dass_evaluations"]["average_depression_score"] == 19.0
    assert stats_body["dass_evaluations"]["average_stress_index"] == 0.48
    assert stats_body["emergencies"] == {"total": 2, "pending": 1, "resolved": 1}
    assert stats_body["relaxation"] == {"total_sessions": 1, "total_duration_seconds": 300}

    # Unfiltered student list sorts high -> moderate -> low and hides sensitive fields
    students_resp = client.get("/api/v1/specialist/students", headers=spec_headers)
    assert students_resp.status_code == 200
    students = students_resp.get_json()["students"]
    assert [s["risk_status"] for s in students] == ["high", "moderate", "low"]
    assert students[0]["latest_stress_index"] == 0.67
    assert students[0]["latest_dass"]["depression_score"] == 28
    assert students[0]["pending_emergency_count"] == 1
    assert students[0]["total_emergency_count"] == 1
    assert "password_hash" not in students[0]
    assert "google_id" not in students[0]

    # Case-insensitive & trimmed risk_status filter
    high_only = client.get(
        "/api/v1/specialist/students?risk_status=%20HIGH%20", headers=spec_headers
    )
    assert high_only.status_code == 200
    assert len(high_only.get_json()["students"]) == 1
    assert high_only.get_json()["students"][0]["email"] == "high@student.telkomuniversity.ac.id"


def test_specialist_emergency_list_and_patch_triage(client, app, monkeypatch):
    """Specialist can filter emergencies and resolve an SOS incident with a trimmed note."""
    spec_token = _login_specialist(client, app)
    spec_headers = {"Authorization": f"Bearer {spec_token}"}

    stu_token = _login_student(
        client, monkeypatch, "sub-sos", "sos@student.telkomuniversity.ac.id", "SOS Student"
    )
    trigger_resp = client.post(
        "/api/v1/emergency/trigger",
        headers={"Authorization": f"Bearer {stu_token}"},
    )
    assert trigger_resp.status_code == 201
    log_id = trigger_resp.get_json()["emergency_log"]["id"]

    pending_resp = client.get("/api/v1/specialist/emergencies?status=pending", headers=spec_headers)
    assert pending_resp.status_code == 200
    items = pending_resp.get_json()["emergencies"]
    assert len(items) == 1
    assert items[0]["id"] == log_id
    assert items[0]["student"]["email"] == "sos@student.telkomuniversity.ac.id"

    # Update status and add specialist follow-up note
    note_text = "  Sudah dihubungi tim konseling TelU Surabaya.  "
    patch_resp = client.patch(
        f"/api/v1/specialist/emergencies/{log_id}",
        headers=spec_headers,
        json={"status": "RESOLVED", "specialist_note": note_text},
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.get_json()["emergency_log"]
    assert updated["status"] == "resolved"
    assert updated["specialist_note"] == note_text.strip()

    # Passing null clears specialist_note
    clear_resp = client.patch(
        f"/api/v1/specialist/emergencies/{log_id}",
        headers=spec_headers,
        json={"specialist_note": None},
    )
    assert clear_resp.status_code == 200
    assert clear_resp.get_json()["emergency_log"]["specialist_note"] is None

    # Missing log returns 404
    missing_resp = client.patch(
        f"/api/v1/specialist/emergencies/{uuid.uuid4()}",
        headers=spec_headers,
        json={"status": "resolved"},
    )
    assert missing_resp.status_code == 404


def test_specialist_csv_export_and_formula_injection_neutralization(client, app, monkeypatch):
    """CSV report exports student DASS metrics and neutralizes formula-injection prefixes."""
    spec_token = _login_specialist(client, app)
    spec_headers = {"Authorization": f"Bearer {spec_token}"}

    _login_student(
        client,
        monkeypatch,
        "sub-csv",
        "csv@student.telkomuniversity.ac.id",
        "=cmd|'/C calc'!A0",
    )
    with app.app_context():
        student = User.query.filter_by(email="csv@student.telkomuniversity.ac.id").one()
        student.username = "=cmd_injection"
        student.risk_status = RiskStatus.HIGH
        db.session.add(
            StressAssessment(
                user_id=student.id,
                stress_index=0.81,
                recommendation="Urgent counseling",
            )
        )
        db.session.commit()

    export_resp = client.get(
        "/api/v1/specialist/reports/export?risk_status=high",
        headers=spec_headers,
    )
    assert export_resp.status_code == 200
    assert export_resp.mimetype == "text/csv"
    assert "jeda-mental-health-report.csv" in export_resp.headers["Content-Disposition"]

    rows = list(csv.DictReader(io.StringIO(export_resp.get_data(as_text=True))))
    assert len(rows) == 1
    assert rows[0]["email"] == "csv@student.telkomuniversity.ac.id"
    assert rows[0]["username"] == "'=cmd_injection"
    assert rows[0]["risk_status"] == "high"
    assert rows[0]["latest_stress_index"] == "0.81"


@pytest.mark.parametrize("limit_val", ["0", "-1", "101", "abc", "", "1.5"])
def test_specialist_list_limit_boundaries(client, app, limit_val):
    """Pagination limit BVA rejects values outside [1, 100] and non-integers."""
    spec_token = _login_specialist(client, app)
    headers = {"Authorization": f"Bearer {spec_token}"}
    assert (
        client.get(f"/api/v1/specialist/students?limit={limit_val}", headers=headers).status_code
        == 400
    )
    assert (
        client.get(f"/api/v1/specialist/emergencies?limit={limit_val}", headers=headers).status_code
        == 400
    )


def test_specialist_limit_accepted_boundaries(client, app):
    """Pagination accepts exact boundary limits 1 and 100."""
    spec_token = _login_specialist(client, app)
    headers = {"Authorization": f"Bearer {spec_token}"}
    assert client.get("/api/v1/specialist/students?limit=1", headers=headers).status_code == 200
    assert client.get("/api/v1/specialist/students?limit=100", headers=headers).status_code == 200
    assert client.get("/api/v1/specialist/emergencies?limit=1", headers=headers).status_code == 200
    assert (
        client.get("/api/v1/specialist/emergencies?limit=100", headers=headers).status_code == 200
    )


@pytest.mark.parametrize("bad_risk", ["", "   ", "critical", "extreme", "123"])
def test_specialist_rejects_invalid_risk_status_filters(client, app, bad_risk):
    """Invalid risk_status query parameters fail cleanly with 400 across student list and CSV export."""
    spec_token = _login_specialist(client, app)
    headers = {"Authorization": f"Bearer {spec_token}"}
    assert (
        client.get(
            f"/api/v1/specialist/students?risk_status={bad_risk}", headers=headers
        ).status_code
        == 400
    )
    assert (
        client.get(
            f"/api/v1/specialist/reports/export?risk_status={bad_risk}", headers=headers
        ).status_code
        == 400
    )


@pytest.mark.parametrize(
    "bad_patch",
    [
        {},
        {"unknown": "field"},
        {"status": ""},
        {"status": "archived"},
        {"status": 123},
        {"specialist_note": ""},
        {"specialist_note": "   "},
        {"specialist_note": 123},
        {"specialist_note": True},
        {"specialist_note": "x" * (MAX_SPECIALIST_NOTE_LENGTH + 1)},
    ],
)
def test_specialist_patch_emergency_validation_partitions(client, app, monkeypatch, bad_patch):
    """Emergency triage PATCH enforces valid status and specialist_note BVA/EP bounds."""
    spec_token = _login_specialist(client, app)
    spec_headers = {"Authorization": f"Bearer {spec_token}"}

    stu_token = _login_student(
        client, monkeypatch, "sub-ep", "ep@student.telkomuniversity.ac.id", "EP Student"
    )
    log_id = client.post(
        "/api/v1/emergency/trigger",
        headers={"Authorization": f"Bearer {stu_token}"},
    ).get_json()["emergency_log"]["id"]

    resp = client.patch(
        f"/api/v1/specialist/emergencies/{log_id}",
        headers=spec_headers,
        json=bad_patch,
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("bad_body", [[], "raw-string", 123, True])
def test_specialist_patch_rejects_non_object_json_bodies(client, app, bad_body):
    """Non-object JSON bodies fail with 400 instead of raising AttributeError."""
    spec_token = _login_specialist(client, app)
    resp = client.patch(
        f"/api/v1/specialist/emergencies/{uuid.uuid4()}",
        headers={"Authorization": f"Bearer {spec_token}"},
        json=bad_body,
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("bad_status", ["", "   ", "archived", "123"])
def test_specialist_emergencies_rejects_invalid_status_filter(client, app, bad_status):
    """Invalid emergency status filter fails cleanly with 400."""
    spec_token = _login_specialist(client, app)
    resp = client.get(
        f"/api/v1/specialist/emergencies?status={bad_status}",
        headers={"Authorization": f"Bearer {spec_token}"},
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("note", ["A", "x" * MAX_SPECIALIST_NOTE_LENGTH])
def test_specialist_patch_accepts_exact_note_boundaries(client, app, monkeypatch, note):
    """specialist_note accepts exact min (1) and max (2000) trimmed character bounds."""
    spec_token = _login_specialist(client, app)
    spec_headers = {"Authorization": f"Bearer {spec_token}"}
    stu_token = _login_student(
        client, monkeypatch, "sub-bva-note", "bva-note@student.telkomuniversity.ac.id", "BVA Note"
    )
    log_id = client.post(
        "/api/v1/emergency/trigger",
        headers={"Authorization": f"Bearer {stu_token}"},
    ).get_json()["emergency_log"]["id"]

    resp = client.patch(
        f"/api/v1/specialist/emergencies/{log_id}",
        headers=spec_headers,
        json={"specialist_note": f"  {note}  "},
    )
    assert resp.status_code == 200
    assert resp.get_json()["emergency_log"]["specialist_note"] == note


def test_specialist_csv_export_empty_database_returns_header_only(client, app):
    """CSV export returns valid header line even when zero students exist."""
    spec_token = _login_specialist(client, app)
    resp = client.get(
        "/api/v1/specialist/reports/export",
        headers={"Authorization": f"Bearer {spec_token}"},
    )
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.get_data(as_text=True))))
    assert len(rows) == 1
    assert rows[0][0] == "student_id"
