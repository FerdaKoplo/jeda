"""Tests for the Emergency / Panic Button module (BVA, EP, and edge cases)."""

import uuid

import pytest

from app.extensions import db
from app.models.user import User
from app.models.wellness import EmergencyLog, EmergencyStatus
from app.services.auth_service import create_spesialis
from app.services.emergency_service import (
    EmergencyValidationError,
    get_emergency_contacts,
    list_emergency_logs,
)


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


def test_emergency_endpoints_require_mahasiswa_role(client, app):
    """Unauthenticated and specialist users cannot access student SOS endpoints."""
    assert client.get("/api/v1/emergency/contacts").status_code == 401
    assert client.post("/api/v1/emergency/trigger").status_code == 401
    assert client.get("/api/v1/emergency/logs").status_code == 401

    with app.app_context():
        create_spesialis(
            email="konselor@telkomuniversity.ac.id",
            username="konselor",
            password="password-123",
        )
    spec_login = client.post(
        "/api/v1/auth/specialist/login",
        json={"email": "konselor@telkomuniversity.ac.id", "password": "password-123"},
    )
    spec_headers = {"Authorization": f"Bearer {spec_login.get_json()['access_token']}"}
    assert client.get("/api/v1/emergency/contacts", headers=spec_headers).status_code == 403
    assert client.post("/api/v1/emergency/trigger", headers=spec_headers).status_code == 403
    assert client.get("/api/v1/emergency/logs", headers=spec_headers).status_code == 403


def test_emergency_contacts_dialer_uris_and_immutability(client, monkeypatch):
    """Contacts include campus counseling and national hotlines with tel: URIs and no GPS."""
    token = _login_student(
        client, monkeypatch, "sub-econt", "econt@student.telkomuniversity.ac.id", "ECont"
    )
    resp = client.get(
        "/api/v1/emergency/contacts",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    contacts = resp.get_json()["contacts"]
    assert len(contacts) == 3
    categories = {item["category"] for item in contacts}
    assert categories == {"campus_counseling", "national_hotline", "national_emergency"}
    for item in contacts:
        assert item["dial_uri"].startswith("tel:")

    local_copy = get_emergency_contacts()
    local_copy[0]["phone"] = "000"
    assert get_emergency_contacts()[0]["phone"] != "000"


@pytest.mark.parametrize("payload", [None, {}, [], "unexpected", 123])
def test_trigger_panic_button_resilient_to_any_or_empty_body(client, monkeypatch, payload):
    """Panic button trigger succeeds without requiring a specific request body."""
    token = _login_student(
        client, monkeypatch, "sub-etrig", "etrig@student.telkomuniversity.ac.id", "ETrig"
    )
    headers = {"Authorization": f"Bearer {token}"}

    if payload is None:
        resp = client.post("/api/v1/emergency/trigger", headers=headers)
    else:
        resp = client.post("/api/v1/emergency/trigger", headers=headers, json=payload)

    assert resp.status_code == 201
    data = resp.get_json()
    assert data["emergency_log"]["status"] == "pending"
    assert data["emergency_log"]["specialist_note"] is None
    assert data["emergency_log"]["triggered_at"] is not None
    assert len(data["contacts"]) == 3


def test_emergency_logs_filtering_cross_user_isolation_and_404(client, app, monkeypatch):
    """Verify pending/resolved filtering, single-log lookup, 404, and cross-user isolation."""
    token_a = _login_student(
        client, monkeypatch, "sub-ea", "ea@student.telkomuniversity.ac.id", "Student EA"
    )
    token_b = _login_student(
        client, monkeypatch, "sub-eb", "eb@student.telkomuniversity.ac.id", "Student EB"
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    first = client.post("/api/v1/emergency/trigger", headers=headers_a).get_json()["emergency_log"]
    second = client.post("/api/v1/emergency/trigger", headers=headers_a).get_json()["emergency_log"]

    with app.app_context():
        resolved_log = db.session.get(EmergencyLog, uuid.UUID(first["id"]))
        assert resolved_log is not None
        resolved_log.status = EmergencyStatus.RESOLVED
        resolved_log.specialist_note = "Sudah dihubungi via konseling kampus."
        db.session.commit()

    # Case-insensitive and trimmed status filter (Equivalence Partitioning)
    pending_list = client.get("/api/v1/emergency/logs?status=PENDING", headers=headers_a)
    resolved_list = client.get("/api/v1/emergency/logs?status=%20resolved%20", headers=headers_a)
    assert pending_list.status_code == 200
    assert [item["id"] for item in pending_list.get_json()["logs"]] == [second["id"]]
    assert resolved_list.status_code == 200
    assert [item["id"] for item in resolved_list.get_json()["logs"]] == [first["id"]]

    # Single-log ownership & 404 checks
    own = client.get(f"/api/v1/emergency/logs/{first['id']}", headers=headers_a)
    assert own.status_code == 200
    assert (
        own.get_json()["emergency_log"]["specialist_note"]
        == "Sudah dihubungi via konseling kampus."
    )

    assert client.get(f"/api/v1/emergency/logs/{first['id']}", headers=headers_b).status_code == 404
    assert (
        client.get(f"/api/v1/emergency/logs/{uuid.uuid4()}", headers=headers_a).status_code == 404
    )
    assert client.get("/api/v1/emergency/logs/not-a-uuid", headers=headers_a).status_code == 404
    assert client.get("/api/v1/emergency/logs", headers=headers_b).get_json()["logs"] == []


@pytest.mark.parametrize("bad_status", ["", "   ", "open", "cancelled", "123"])
def test_emergency_logs_reject_invalid_status_partitions(client, monkeypatch, bad_status):
    """Invalid status query values return 400."""
    token = _login_student(
        client, monkeypatch, "sub-estat", "estat@student.telkomuniversity.ac.id", "EStat"
    )
    resp = client.get(
        f"/api/v1/emergency/logs?status={bad_status}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("bad_limit", ["0", "-1", "101", "abc", "", "1.5"])
def test_emergency_logs_reject_invalid_limit_boundaries(client, monkeypatch, bad_limit):
    """Out-of-range and non-integer limit values return 400."""
    token = _login_student(
        client, monkeypatch, "sub-elim", "elim@student.telkomuniversity.ac.id", "ELim"
    )
    resp = client.get(
        f"/api/v1/emergency/logs?limit={bad_limit}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400


def test_emergency_logs_accept_limit_boundaries_and_reject_bool_service(client, app, monkeypatch):
    """limit=1 and limit=100 succeed; boolean limit raises EmergencyValidationError."""
    token = _login_student(
        client, monkeypatch, "sub-ebva", "ebva@student.telkomuniversity.ac.id", "EBva"
    )
    headers = {"Authorization": f"Bearer {token}"}

    client.post("/api/v1/emergency/trigger", headers=headers)
    client.post("/api/v1/emergency/trigger", headers=headers)

    one = client.get("/api/v1/emergency/logs?limit=1", headers=headers)
    hundred = client.get("/api/v1/emergency/logs?limit=100", headers=headers)
    assert one.status_code == 200
    assert len(one.get_json()["logs"]) == 1
    assert hundred.status_code == 200
    assert len(hundred.get_json()["logs"]) == 2

    with app.app_context(), pytest.raises(EmergencyValidationError):
        list_emergency_logs(uuid.uuid4(), limit=True)


def test_emergency_deleted_user_returns_404(client, app, monkeypatch):
    """Deleted user JWT receives 404 on SOS trigger."""
    token = _login_student(
        client, monkeypatch, "sub-edel", "edel@student.telkomuniversity.ac.id", "EDel"
    )
    with app.app_context():
        user = User.query.filter_by(email="edel@student.telkomuniversity.ac.id").one()
        db.session.delete(user)
        db.session.commit()

    resp = client.post(
        "/api/v1/emergency/trigger",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404
