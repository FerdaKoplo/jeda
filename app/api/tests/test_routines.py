"""Tests for the Routines / Agenda module."""

import pytest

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


@pytest.mark.parametrize("bad_body", [[], "raw-string", 123, True])
def test_routines_reject_non_object_json_bodies(client, monkeypatch, bad_body):
    """POST and PATCH reject non-object JSON payloads with 400."""
    token = _login_student(
        client, monkeypatch, "sub-rbody", "rbody@student.telkomuniversity.ac.id", "RBody"
    )
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "activity",
            "title": "Jalan Pagi",
            "start_time": "2026-04-21T06:00:00+00:00",
            "end_time": "2026-04-21T06:30:00+00:00",
        },
    )
    routine_id = created.get_json()["routine"]["id"]

    assert client.post("/api/v1/routines", headers=headers, json=bad_body).status_code == 400
    assert (
        client.patch(f"/api/v1/routines/{routine_id}", headers=headers, json=bad_body).status_code
        == 400
    )


@pytest.mark.parametrize(
    "bad_payload",
    [
        {
            "category": "academic",
            "title": 123,
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T09:00:00+00:00",
        },
        {
            "category": "academic",
            "title": "   ",
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T09:00:00+00:00",
        },
        {
            "category": "academic",
            "title": "x" * 201,
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T09:00:00+00:00",
        },
        {
            "category": "academic",
            "title": "OK",
            "description": 99,
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T09:00:00+00:00",
        },
        {
            "category": "academic",
            "title": "OK",
            "recommended_coping": "x" * 121,
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T09:00:00+00:00",
        },
        {
            "category": "academic",
            "title": "OK",
            "start_time": 123,
            "end_time": "2026-04-21T09:00:00+00:00",
        },
        {
            "category": "academic",
            "title": "OK",
            "status": "unknown",
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T09:00:00+00:00",
        },
    ],
)
def test_routine_field_type_and_length_validation(client, monkeypatch, bad_payload):
    """Reject non-string fields, blank/oversized titles, oversized coping, and bad statuses."""
    token = _login_student(
        client, monkeypatch, "sub-rtypes", "rtypes@student.telkomuniversity.ac.id", "RTypes"
    )
    resp = client.post(
        "/api/v1/routines",
        headers={"Authorization": f"Bearer {token}"},
        json=bad_payload,
    )
    assert resp.status_code == 400


def test_partial_patch_time_comparison_and_coping_clear(client, monkeypatch):
    """Partial PATCH of only start_time or end_time compares safely across naive/aware datetimes."""
    token = _login_student(
        client, monkeypatch, "sub-patch", "patch@student.telkomuniversity.ac.id", "Patcher"
    )
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "academic",
            "title": "Tugas Akhir",
            "start_time": "2026-04-21T08:00:00+00:00",
            "end_time": "2026-04-21T10:00:00+00:00",
        },
    )
    routine_id = created.get_json()["routine"]["id"]

    # Updating only end_time to a later valid time succeeds
    ok_end = client.patch(
        f"/api/v1/routines/{routine_id}",
        headers=headers,
        json={"end_time": "2026-04-21T11:30:00+00:00"},
    )
    assert ok_end.status_code == 200

    # Updating only start_time past end_time fails cleanly with 400
    bad_start = client.patch(
        f"/api/v1/routines/{routine_id}",
        headers=headers,
        json={"start_time": "2026-04-21T12:00:00+00:00"},
    )
    assert bad_start.status_code == 400

    # Clearing recommended_coping to empty triggers fallback in daily summary
    cleared = client.patch(
        f"/api/v1/routines/{routine_id}",
        headers=headers,
        json={"recommended_coping": "   "},
    )
    assert cleared.status_code == 200
    assert cleared.get_json()["routine"]["recommended_coping"] is None

    summary = client.get("/api/v1/routines/summary?date=2026-04-21", headers=headers)
    assert summary.status_code == 200
    assert summary.get_json()["recommended_coping"] == ["Latihan Nafas", "Pomodoro"]


@pytest.mark.parametrize(
    "query",
    [
        "month=2026-4",
        "month=2026-13",
        "month=2026-00",
        "date=20260421",
        "date=",
        "date=2026-04-21&month=2026-04",
        "category=unknown",
        "status=invalid",
    ],
)
def test_routine_filter_query_edge_cases(client, monkeypatch, query):
    """Reject malformed date/month formats, combined date+month, and invalid filter values."""
    token = _login_student(
        client, monkeypatch, "sub-flt", "flt@student.telkomuniversity.ac.id", "Filter"
    )
    resp = client.get(
        f"/api/v1/routines?{query}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400


def test_december_month_filter_and_overnight_sleep_attribution(client, monkeypatch):
    """Verify December rollover filter and overnight sleep window attribution (419m vs 420m)."""
    token = _login_student(
        client, monkeypatch, "sub-ov", "ov@student.telkomuniversity.ac.id", "Overnight"
    )
    headers = {"Authorization": f"Bearer {token}"}

    # December routine (tests month == 12 -> next year rollover)
    dec = client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "academic",
            "title": "UAS Desember",
            "start_time": "2026-12-31T15:00:00+07:00",
            "end_time": "2026-12-31T17:00:00+07:00",
        },
    )
    assert dec.status_code == 201
    dec_list = client.get("/api/v1/routines?month=2026-12", headers=headers)
    assert dec_list.status_code == 200
    assert len(dec_list.get_json()["routines"]) == 1

    # Night 1: 2026-04-20 23:00 -> 2026-04-21 05:59 UTC (419 minutes -> inadequate!)
    client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "sleep",
            "title": "Tidur 6j59m",
            "start_time": "2026-04-20T23:00:00+00:00",
            "end_time": "2026-04-21T05:59:00+00:00",
        },
    )
    # Night 2: 2026-04-21 23:00 -> 2026-04-22 06:00 UTC (420 minutes -> adequate, belongs to 2026-04-22!)
    client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "sleep",
            "title": "Tidur 7j00m",
            "start_time": "2026-04-21T23:00:00+00:00",
            "end_time": "2026-04-22T06:00:00+00:00",
        },
    )

    apr21 = client.get("/api/v1/routines/summary?date=2026-04-21", headers=headers).get_json()
    assert apr21["sleep_minutes"] == 419
    assert apr21["sleep_adequate"] is False

    apr22 = client.get("/api/v1/routines/summary?date=2026-04-22", headers=headers).get_json()
    assert apr22["sleep_minutes"] == 420
    assert apr22["sleep_adequate"] is True


def test_manual_calendar_date_only_and_start_time_only_inputs(client, monkeypatch):
    """Users can manually add calendar items with date-only, start_time-only, or personal/other categories."""
    token = _login_student(
        client, monkeypatch, "sub-man", "man@student.telkomuniversity.ac.id", "Manual"
    )
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Date-only manual calendar entry
    date_only = client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "personal",
            "title": "Rapat Organisasi Mahasiswa",
            "date": "2026-04-25",
        },
    )
    assert date_only.status_code == 201
    assert date_only.get_json()["routine"]["category"] == "personal"

    # 2. Start-time only (defaults end_time to +1h)
    start_only = client.post(
        "/api/v1/routines",
        headers=headers,
        json={
            "category": "other",
            "title": "Konsultasi Dosen Wali",
            "start_time": "2026-04-25T14:00:00+00:00",
        },
    )
    assert start_only.status_code == 201
    r2 = start_only.get_json()["routine"]
    assert r2["end_time"].startswith("2026-04-25T15:00:00")

    summary = client.get("/api/v1/routines/summary?date=2026-04-25", headers=headers).get_json()
    assert summary["total_routines"] == 2
    assert summary["academic_count"] == 0

    # 3. Sleep still requires explicit start_time & end_time; mixing date + start_time returns 400
    assert (
        client.post(
            "/api/v1/routines",
            headers=headers,
            json={"category": "sleep", "title": "Tidur", "date": "2026-04-25"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/routines",
            headers=headers,
            json={"category": "sleep", "title": "Tidur", "start_time": "2026-04-25T22:00:00+00:00"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/routines",
            headers=headers,
            json={
                "category": "personal",
                "title": "Ambiguous",
                "date": "2026-04-25",
                "start_time": "2026-04-25T10:00:00+00:00",
            },
        ).status_code
        == 400
    )
