"""Unit tests for early authentication (Google Auth, specialist login, JWT, RBAC)."""

from flask import jsonify

from app.models.user import User, UserRole
from app.services.auth_service import create_spesialis
from app.utils import role_required


def test_google_login_registers_and_reuses_mahasiswa(client, app, monkeypatch):
    """First Google login creates a mahasiswa account; second login reuses it."""
    monkeypatch.setattr(
        "app.services.auth_service.verify_google_id_token",
        lambda _token: {
            "sub": "google-sub-123",
            "email": "ivan@student.telkomuniversity.ac.id",
            "name": "Ahmad Ivan",
            "email_verified": True,
        },
    )

    first = client.post("/api/v1/auth/google", json={"id_token": "valid-token"})
    assert first.status_code == 200
    body = first.get_json()
    assert body["user"]["role"] == "mahasiswa"
    assert body["user"]["email"] == "ivan@student.telkomuniversity.ac.id"
    assert body["access_token"]
    assert body["refresh_token"]

    second = client.post("/api/v1/auth/google", json={"id_token": "valid-token"})
    assert second.status_code == 200
    with app.app_context():
        assert User.query.count() == 1


def test_google_login_validation_and_error_paths(client, monkeypatch):
    """Missing or invalid Google tokens return 400 and 401 respectively."""
    missing = client.post("/api/v1/auth/google", json={})
    assert missing.status_code == 400

    def _raise_invalid(_token):
        raise ValueError("Invalid token")

    monkeypatch.setattr("app.services.auth_service.verify_google_id_token", _raise_invalid)
    invalid = client.post("/api/v1/auth/google", json={"id_token": "bad-token"})
    assert invalid.status_code == 401


def test_google_login_blocks_specialist_account(client, app, monkeypatch):
    """Specialist accounts cannot sign in through student Google Auth."""
    with app.app_context():
        create_spesialis(
            email="konselor@telkomuniversity.ac.id",
            username="konselor_1",
            password="secure-password",
        )

    monkeypatch.setattr(
        "app.services.auth_service.verify_google_id_token",
        lambda _token: {
            "sub": "google-sub-999",
            "email": "konselor@telkomuniversity.ac.id",
            "name": "Konselor",
            "email_verified": True,
        },
    )

    resp = client.post("/api/v1/auth/google", json={"id_token": "valid-token"})
    assert resp.status_code == 403


def test_specialist_login_and_me_and_refresh(client, app):
    """Specialist login issues access/refresh tokens that work on /me and /refresh."""
    with app.app_context():
        create_spesialis(
            email="psikolog@telkomuniversity.ac.id",
            username="psikolog_telu",
            password="strong-password-123",
        )

    bad = client.post(
        "/api/v1/auth/specialist/login",
        json={"email": "psikolog@telkomuniversity.ac.id", "password": "wrong"},
    )
    assert bad.status_code == 401

    ok = client.post(
        "/api/v1/auth/specialist/login",
        json={
            "email": "psikolog@telkomuniversity.ac.id",
            "password": "strong-password-123",
        },
    )
    assert ok.status_code == 200
    tokens = ok.get_json()
    assert tokens["user"]["role"] == UserRole.SPESIALIS.value

    unauth_me = client.get("/api/v1/auth/me")
    assert unauth_me.status_code == 401

    me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 200
    assert me.get_json()["user"]["username"] == "psikolog_telu"

    refreshed = client.post(
        "/api/v1/auth/refresh",
        headers={"Authorization": f"Bearer {tokens['refresh_token']}"},
    )
    assert refreshed.status_code == 200
    assert refreshed.get_json()["access_token"]


def test_role_required_enforces_role_access(app, client, monkeypatch):
    """@role_required permits matching role and rejects other roles with 403."""

    @app.get("/_test/specialist-only")
    @role_required("spesialis")
    def _specialist_only():
        return jsonify({"ok": True}), 200

    monkeypatch.setattr(
        "app.services.auth_service.verify_google_id_token",
        lambda _token: {
            "sub": "google-sub-student",
            "email": "mhs@student.telkomuniversity.ac.id",
            "name": "Mahasiswa",
            "email_verified": True,
        },
    )
    student_login = client.post("/api/v1/auth/google", json={"id_token": "valid"})
    student_token = student_login.get_json()["access_token"]

    denied = client.get(
        "/_test/specialist-only",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert denied.status_code == 403
