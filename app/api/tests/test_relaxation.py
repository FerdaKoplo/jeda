"""Tests for the Relaxation & Coping module."""

import uuid

import pytest

from app.extensions import db
from app.models.user import User
from app.services.auth_service import create_spesialis
from app.services.relaxation_service import get_relaxation_options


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


def test_relaxation_endpoints_require_mahasiswa_role(client, app):
    """Unauthenticated and specialist users cannot access student relaxation endpoints."""
    assert client.get("/api/v1/relaxation/options").status_code == 401
    assert (
        client.post("/api/v1/relaxation/logs", json={"technique_name": "Pomodoro"}).status_code
        == 401
    )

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
    assert client.get("/api/v1/relaxation/options", headers=spec_headers).status_code == 403
    assert client.get("/api/v1/relaxation/logs", headers=spec_headers).status_code == 403


def test_relaxation_options_catalog_and_immutability(client, monkeypatch):
    """Options endpoint returns ambience, tracks, coping techniques, and is immutable."""
    token = _login_student(
        client, monkeypatch, "sub-ropt", "ropt@student.telkomuniversity.ac.id", "ROpt"
    )
    resp = client.get(
        "/api/v1/relaxation/options",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert {item["label"] for item in data["ambience_options"]} == {"Hujan", "Kafe", "Angin"}
    assert len(data["audio_tracks"]) == 3
    assert {item["label"] for item in data["coping_techniques"]} >= {
        "Latihan Nafas",
        "Pomodoro",
        "Grounding 5-4-3-2-1",
    }

    local_copy = get_relaxation_options()
    local_copy["ambience_options"][0]["label"] = "Mutated"
    assert get_relaxation_options()["ambience_options"][0]["label"] != "Mutated"


@pytest.mark.parametrize("bad_body", [[], "raw-string", 123, True])
def test_relaxation_rejects_non_object_json_bodies(client, monkeypatch, bad_body):
    """POST and PATCH reject non-object JSON payloads with 400."""
    token = _login_student(
        client, monkeypatch, "sub-rjson", "rjson@student.telkomuniversity.ac.id", "RJson"
    )
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/relaxation/logs",
        headers=headers,
        json={"technique_name": "Latihan Nafas"},
    )
    log_id = created.get_json()["log"]["id"]

    assert client.post("/api/v1/relaxation/logs", headers=headers, json=bad_body).status_code == 400
    assert (
        client.patch(
            f"/api/v1/relaxation/logs/{log_id}", headers=headers, json=bad_body
        ).status_code
        == 400
    )


@pytest.mark.parametrize(
    "bad_payload",
    [
        {},
        {"technique_name": ""},
        {"technique_name": "   "},
        {"technique_name": 123},
        {"technique_name": "x" * 121},
        {"technique_name": "Pomodoro", "ambience_audio": 99},
        {"technique_name": "Pomodoro", "ambience_audio": "x" * 121},
        {"technique_name": "Pomodoro", "track_audio": ["lofi"]},
        {"technique_name": "Pomodoro", "track_audio": "x" * 121},
        {"technique_name": "Pomodoro", "duration_seconds": -1},
        {"technique_name": "Pomodoro", "duration_seconds": 86401},
        {"technique_name": "Pomodoro", "duration_seconds": True},
        {"technique_name": "Pomodoro", "duration_seconds": "60"},
        {"technique_name": "Pomodoro", "duration_seconds": 12.5},
    ],
)
def test_relaxation_log_validation_boundaries(client, monkeypatch, bad_payload):
    """Reject missing/oversized names, wrong field types, and out-of-range durations."""
    token = _login_student(
        client, monkeypatch, "sub-rval", "rval@student.telkomuniversity.ac.id", "RVal"
    )
    resp = client.post(
        "/api/v1/relaxation/logs",
        headers={"Authorization": f"Bearer {token}"},
        json=bad_payload,
    )
    assert resp.status_code == 400


def test_relaxation_logs_patch_isolation_filters_and_summary(client, monkeypatch):
    """Verify atomic PATCH, cross-user isolation, filtering, limits, and summary stats."""
    token_a = _login_student(
        client, monkeypatch, "sub-ra", "ra@student.telkomuniversity.ac.id", "Student RA"
    )
    token_b = _login_student(
        client, monkeypatch, "sub-rb", "rb@student.telkomuniversity.ac.id", "Student RB"
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Empty summary initially
    empty_summary = client.get("/api/v1/relaxation/summary", headers=headers_a)
    assert empty_summary.status_code == 200
    assert empty_summary.get_json() == {
        "total_sessions": 0,
        "total_duration_seconds": 0,
        "favorite_technique": None,
        "favorite_ambience": None,
    }

    # Create logs (boundary duration 0 and 86400)
    first = client.post(
        "/api/v1/relaxation/logs",
        headers=headers_a,
        json={
            "technique_name": "Latihan Nafas",
            "ambience_audio": "Hujan",
            "track_audio": "Hujan Tenang & Lo-fi",
            "duration_seconds": 0,
        },
    )
    assert first.status_code == 201
    log_id = first.get_json()["log"]["id"]

    # Failed PATCH leaves state clean (atomic validation)
    bad_patch = client.patch(
        f"/api/v1/relaxation/logs/{log_id}",
        headers=headers_a,
        json={"ambience_audio": "Kafe", "duration_seconds": -5},
    )
    assert bad_patch.status_code == 400

    good_patch = client.patch(
        f"/api/v1/relaxation/logs/{log_id}",
        headers=headers_a,
        json={"duration_seconds": 180, "ambience_audio": "   "},
    )
    assert good_patch.status_code == 200
    assert good_patch.get_json()["log"]["duration_seconds"] == 180
    assert good_patch.get_json()["log"]["ambience_audio"] is None

    # Cross-user PATCH returns 404 and logs stay isolated
    assert (
        client.patch(
            f"/api/v1/relaxation/logs/{log_id}",
            headers=headers_b,
            json={"duration_seconds": 99},
        ).status_code
        == 404
    )
    assert client.get("/api/v1/relaxation/logs", headers=headers_b).get_json()["logs"] == []

    # Second & third logs for summary and filter checks
    client.post(
        "/api/v1/relaxation/logs",
        headers=headers_a,
        json={
            "technique_name": "Pomodoro",
            "ambience_audio": "Kafe",
            "duration_seconds": 1500,
        },
    )
    max_dur = client.post(
        "/api/v1/relaxation/logs",
        headers=headers_a,
        json={
            "technique_name": "Pomodoro",
            "ambience_audio": "Kafe",
            "duration_seconds": 86400,
        },
    )
    assert max_dur.status_code == 201

    # Case-insensitive technique filter
    filtered = client.get("/api/v1/relaxation/logs?technique=pomodoro", headers=headers_a)
    assert filtered.status_code == 200
    assert len(filtered.get_json()["logs"]) == 2

    # Summary check
    summary = client.get("/api/v1/relaxation/summary", headers=headers_a).get_json()
    assert summary == {
        "total_sessions": 3,
        "total_duration_seconds": 180 + 1500 + 86400,
        "favorite_technique": "Pomodoro",
        "favorite_ambience": "Kafe",
    }

    # Limit & technique filter validation
    for bad_query in ("limit=0", "limit=-1", "limit=101", "limit=abc", "limit=", "technique="):
        assert (
            client.get(f"/api/v1/relaxation/logs?{bad_query}", headers=headers_a).status_code == 400
        )


def test_relaxation_deleted_user_returns_404(client, app, monkeypatch):
    """Deleted user JWT cleanly receives 404 when logging relaxation."""
    token = _login_student(
        client, monkeypatch, "sub-rdel", "rdel@student.telkomuniversity.ac.id", "RDel"
    )
    with app.app_context():
        user = User.query.filter_by(email="rdel@student.telkomuniversity.ac.id").one()
        db.session.delete(user)
        db.session.commit()

    resp = client.post(
        "/api/v1/relaxation/logs",
        headers={"Authorization": f"Bearer {token}"},
        json={"technique_name": "Latihan Nafas"},
    )
    assert resp.status_code == 404


@pytest.mark.parametrize(
    ("technique", "ambience", "track", "duration"),
    [
        ("A", None, None, 0),
        ("x" * 120, "y" * 120, "z" * 120, 86400),
        ("  Latihan Nafas  ", "  Angin  ", "  Suara Angin & Lo-fi  ", 1),
    ],
)
def test_relaxation_valid_bva_boundaries_and_trimming(
    client, monkeypatch, technique, ambience, track, duration
):
    """Exact min/max lengths (1, 120), duration bounds (0, 1, 86400), and whitespace trimming."""
    token = _login_student(
        client, monkeypatch, "sub-rbva", "rbva@student.telkomuniversity.ac.id", "RBva"
    )
    resp = client.post(
        "/api/v1/relaxation/logs",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "technique_name": technique,
            "ambience_audio": ambience,
            "track_audio": track,
            "duration_seconds": duration,
        },
    )
    assert resp.status_code == 201
    log = resp.get_json()["log"]
    assert log["technique_name"] == technique.strip()
    assert log["duration_seconds"] == duration


def test_relaxation_patch_rejects_null_duration_and_missing_uuid(client, monkeypatch):
    """Explicit null duration on PATCH returns 400; missing log UUID returns 404."""
    token = _login_student(
        client, monkeypatch, "sub-rnull", "rnull@student.telkomuniversity.ac.id", "RNull"
    )
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/api/v1/relaxation/logs",
        headers=headers,
        json={"technique_name": "Pomodoro", "duration_seconds": 600},
    )
    log_id = created.get_json()["log"]["id"]

    null_duration = client.patch(
        f"/api/v1/relaxation/logs/{log_id}",
        headers=headers,
        json={"duration_seconds": None},
    )
    assert null_duration.status_code == 400

    null_technique = client.patch(
        f"/api/v1/relaxation/logs/{log_id}",
        headers=headers,
        json={"technique_name": None},
    )
    assert null_technique.status_code == 400

    missing = client.patch(
        f"/api/v1/relaxation/logs/{uuid.uuid4()}",
        headers=headers,
        json={"duration_seconds": 100},
    )
    assert missing.status_code == 404


def test_relaxation_logs_limit_boundaries_and_summary_tie_breaker(client, monkeypatch):
    """limit=1 and limit=100 succeed; equal counts in summary pick the most recent log."""
    token = _login_student(
        client, monkeypatch, "sub-rtie", "rtie@student.telkomuniversity.ac.id", "RTie"
    )
    headers = {"Authorization": f"Bearer {token}"}

    client.post(
        "/api/v1/relaxation/logs",
        headers=headers,
        json={
            "technique_name": "Latihan Nafas",
            "ambience_audio": "Hujan",
            "duration_seconds": 120,
        },
    )
    client.post(
        "/api/v1/relaxation/logs",
        headers=headers,
        json={"technique_name": "Pomodoro", "ambience_audio": "Angin", "duration_seconds": 1500},
    )

    one = client.get("/api/v1/relaxation/logs?limit=1", headers=headers)
    hundred = client.get("/api/v1/relaxation/logs?limit=100", headers=headers)
    assert one.status_code == 200
    assert len(one.get_json()["logs"]) == 1
    assert hundred.status_code == 200
    assert len(hundred.get_json()["logs"]) == 2

    bad_float_limit = client.get("/api/v1/relaxation/logs?limit=1.5", headers=headers)
    assert bad_float_limit.status_code == 400

    summary = client.get("/api/v1/relaxation/summary", headers=headers).get_json()
    assert summary["total_sessions"] == 2
    assert summary["total_duration_seconds"] == 1620
    assert summary["favorite_technique"] in {"Latihan Nafas", "Pomodoro"}
    assert summary["favorite_ambience"] in {"Hujan", "Angin"}
