"""Tests for the Routines / Agenda module."""

from app.services.auth_service import create_spesialis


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


def test_routines_require_mahasiswa_role(client, app):
    """Unauthenticated and specialist users cannot access student routine endpoints."""
    assert client.get("/api/v1/routines").status_code == 401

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
    spec_token = spec_login.get_json()["access_token"]

    denied = client.get(
        "/api/v1/routines",
        headers={"Authorization": f"Bearer {spec_token}"},
    )
    assert denied.status_code == 403


def test_routine_crud_filters_and_user_isolation(client, monkeypatch):
    """Students can CRUD and filter their own routines; other users get 404."""
    token_a = _login_student(
        client, monkeypatch, "sub-a", "a@student.telkomuniversity.ac.id", "Student A"
    )
    token_b = _login_student(
        client, monkeypatch, "sub-b", "b@student.telkomuniversity.ac.id", "Student B"
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    created = client.post(
        "/api/v1/routines",
        headers=headers_a,
        json={
            "category": "academic",
            "title": "Persiapan UTS Rekayasa Perangkat Lunak",
            "description": "Review materi XP dan DASS-21",
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T10:00:00+00:00",
        },
    )
    assert created.status_code == 201
    routine = created.get_json()["routine"]
    routine_id = routine["id"]
    assert routine["status"] == "pending"
    assert routine["recommended_coping"] == "Pomodoro"

    listed_month = client.get("/api/v1/routines?month=2026-04", headers=headers_a)
    assert listed_month.status_code == 200
    assert len(listed_month.get_json()["routines"]) == 1

    listed_other_month = client.get("/api/v1/routines?month=2026-05", headers=headers_a)
    assert listed_other_month.status_code == 200
    assert listed_other_month.get_json()["routines"] == []

    # Cross-user isolation checks
    assert client.get(f"/api/v1/routines/{routine_id}", headers=headers_b).status_code == 404
    assert (
        client.patch(
            f"/api/v1/routines/{routine_id}",
            headers=headers_b,
            json={"status": "completed"},
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/routines/{routine_id}", headers=headers_b).status_code == 404

    updated = client.patch(
        f"/api/v1/routines/{routine_id}",
        headers=headers_a,
        json={"status": "completed", "recommended_coping": "Latihan Nafas"},
    )
    assert updated.status_code == 200
    assert updated.get_json()["routine"]["status"] == "completed"
    assert updated.get_json()["routine"]["recommended_coping"] == "Latihan Nafas"

    deleted = client.delete(f"/api/v1/routines/{routine_id}", headers=headers_a)
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/routines/{routine_id}", headers=headers_a).status_code == 404


def test_routine_validation_boundaries(client, monkeypatch):
    """Invalid category, status, date, and end_time <= start_time return 400."""
    token = _login_student(
        client, monkeypatch, "sub-val", "val@student.telkomuniversity.ac.id", "Validator"
    )
    headers = {"Authorization": f"Bearer {token}"}

    bad_category = client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "gaming",
            "title": "Invalid",
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T09:00:00+00:00",
        },
    )
    assert bad_category.status_code == 400

    bad_range = client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "sleep",
            "title": "Tidur",
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T08:00:00+00:00",
        },
    )
    assert bad_range.status_code == 400

    bad_date_filter = client.get("/api/v1/routines?date=not-a-date", headers=headers)
    assert bad_date_filter.status_code == 400


def test_daily_summary_sleep_adequacy_boundaries(client, monkeypatch):
    """Daily summary flags sleep < 7h as insufficient and >= 7h as sufficient."""
    token = _login_student(
        client, monkeypatch, "sub-sleep", "sleep@student.telkomuniversity.ac.id", "Sleeper"
    )
    headers = {"Authorization": f"Bearer {token}"}

    # 5 hours 30 minutes sleep + 1 academic task
    client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "sleep",
            "title": "Tidur Malam",
            "start_time": "2026-04-21T00:00:00+00:00",
            "end_time": "2026-04-21T05:30:00+00:00",
        },
    )
    client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "academic",
            "title": "Deadline Tugas",
            "start_time": "2026-04-21T09:00:00+00:00",
            "end_time": "2026-04-21T11:00:00+00:00",
        },
    )

    low_sleep = client.get("/api/v1/routines/summary?date=2026-04-21", headers=headers)
    assert low_sleep.status_code == 200
    low_data = low_sleep.get_json()
    assert low_data["sleep_minutes"] == 330
    assert low_data["sleep_adequate"] is False
    assert low_data["academic_count"] == 1
    assert "Pomodoro" in low_data["recommended_coping"]

    # 7 hours 30 minutes sleep on another day
    client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "sleep",
            "title": "Tidur Cukup",
            "start_time": "2026-04-19T00:00:00+00:00",
            "end_time": "2026-04-19T07:30:00+00:00",
        },
    )
    good_sleep = client.get("/api/v1/routines/summary?date=2026-04-19", headers=headers)
    assert good_sleep.status_code == 200
    good_data = good_sleep.get_json()
    assert good_data["sleep_minutes"] == 450
    assert good_data["sleep_adequate"] is True
