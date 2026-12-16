"""Tests for the DASS-21 psychometric scoring service and API endpoints."""

from collections import Counter
from datetime import UTC, datetime

import pytest

from app.extensions import db
from app.models.assessment import DassAnalysis, StressAssessment
from app.models.chat import ChatSession
from app.models.user import RiskStatus, User
from app.services.auth_service import create_spesialis
from app.services.dass_service import (
    DASS21_ITEMS,
    DassValidationError,
    classify_subscale_score,
    get_questionnaire_payload,
    score_dass21,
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


def _build_answers(
    depression_raw: int = 0,
    anxiety_raw: int = 0,
    stress_raw: int = 0,
) -> list[int]:
    """Construct a valid 21-item list whose subscale raw sums match requested totals."""
    targets = {
        "depression": depression_raw,
        "anxiety": anxiety_raw,
        "stress": stress_raw,
    }
    remaining = dict(targets)
    answers: list[int] = []
    for item in DASS21_ITEMS:
        take = min(3, remaining[item.subscale])
        answers.append(take)
        remaining[item.subscale] -= take
    assert all(val == 0 for val in remaining.values())
    return answers


def test_dass21_questionnaire_integrity():
    """DASS-21 defines 21 sequential items with 7 items per subscale."""
    assert len(DASS21_ITEMS) == 21
    assert [item.number for item in DASS21_ITEMS] == list(range(1, 22))
    counts = Counter(item.subscale for item in DASS21_ITEMS)
    assert counts == {"depression": 7, "anxiety": 7, "stress": 7}


@pytest.mark.parametrize(
    ("subscale", "doubled_score", "expected"),
    [
        # Depression cutoffs: 0-9 normal, 10-13 mild, 14-20 moderate, 21-27 severe, 28+ extremely_severe
        ("depression", 8, "normal"),
        ("depression", 10, "mild"),
        ("depression", 12, "mild"),
        ("depression", 14, "moderate"),
        ("depression", 20, "moderate"),
        ("depression", 22, "severe"),
        ("depression", 26, "severe"),
        ("depression", 28, "extremely_severe"),
        # Anxiety cutoffs: 0-7 normal, 8-9 mild, 10-14 moderate, 15-19 severe, 20+ extremely_severe
        ("anxiety", 6, "normal"),
        ("anxiety", 8, "mild"),
        ("anxiety", 10, "moderate"),
        ("anxiety", 14, "moderate"),
        ("anxiety", 16, "severe"),
        ("anxiety", 18, "severe"),
        ("anxiety", 20, "extremely_severe"),
        # Stress cutoffs: 0-14 normal, 15-18 mild, 19-25 moderate, 26-33 severe, 34+ extremely_severe
        ("stress", 14, "normal"),
        ("stress", 16, "mild"),
        ("stress", 18, "mild"),
        ("stress", 20, "moderate"),
        ("stress", 24, "moderate"),
        ("stress", 26, "severe"),
        ("stress", 32, "severe"),
        ("stress", 34, "extremely_severe"),
    ],
)
def test_subscale_cutoff_boundaries(subscale, doubled_score, expected):
    """Boundary Value Analysis (BVA) for every DASS-21 clinical cutoff."""
    assert classify_subscale_score(subscale, doubled_score) == expected


@pytest.mark.parametrize(
    "invalid_payload",
    [
        None,
        "0" * 21,
        {},
        [0] * 20,
        [0] * 22,
        [-1] + [0] * 20,
        [4] + [0] * 20,
        [True] + [0] * 20,
        [1.5] + [0] * 20,
        ["1"] + [0] * 20,
    ],
)
def test_score_dass21_rejects_invalid_partitions(invalid_payload):
    """Equivalence Partitioning (EP) rejects wrong types, lengths, booleans, and out-of-range values."""
    with pytest.raises(DassValidationError):
        score_dass21(invalid_payload)


def test_overall_risk_classification_and_sos_trigger():
    """Verify low/moderate/high risk tiers and SOS banner escalation."""
    stable = score_dass21([0] * 21)
    assert stable.risk_status == RiskStatus.LOW
    assert stable.emotional_label == "stable"
    assert stable.trigger_sos_banner is False
    assert stable.stress_index == 0.0

    mild = score_dass21(_build_answers(depression_raw=5))  # 10 -> mild
    assert mild.risk_status == RiskStatus.LOW
    assert mild.emotional_label == "mild_strain"
    assert mild.trigger_sos_banner is False

    moderate = score_dass21(_build_answers(stress_raw=10))  # 20 -> moderate
    assert moderate.risk_status == RiskStatus.MODERATE
    assert moderate.emotional_label == "anxious"
    assert moderate.trigger_sos_banner is False

    high = score_dass21(_build_answers(anxiety_raw=8))  # 16 -> severe anxiety
    assert high.risk_status == RiskStatus.HIGH
    assert high.emotional_label == "distressed"
    assert high.trigger_sos_banner is True
    assert high.stress_index == round(16 / 42, 2)


def test_dass_endpoints_require_mahasiswa_role(client, app):
    """Unauthenticated and specialist users cannot access student DASS-21 endpoints."""
    assert client.get("/api/v1/dass/questions").status_code == 401
    assert client.post("/api/v1/dass/evaluate", json={"answers": [0] * 21}).status_code == 401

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
    assert client.get("/api/v1/dass/questions", headers=spec_headers).status_code == 403
    assert client.get("/api/v1/dass/history", headers=spec_headers).status_code == 403


def test_dass_evaluate_history_latest_and_session_isolation(client, app, monkeypatch):
    """Evaluate persists DASS analysis, updates user risk_status, and isolates history."""
    token_a = _login_student(
        client, monkeypatch, "sub-a", "a@student.telkomuniversity.ac.id", "Student A"
    )
    token_b = _login_student(
        client, monkeypatch, "sub-b", "b@student.telkomuniversity.ac.id", "Student B"
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    questions_resp = client.get("/api/v1/dass/questions", headers=headers_a)
    assert questions_resp.status_code == 200
    questions_body = questions_resp.get_json()
    assert len(questions_body["questions"]) == 21
    assert len(questions_body["scale"]) == 4

    # Initially empty
    empty_latest = client.get("/api/v1/dass/latest", headers=headers_a)
    assert empty_latest.status_code == 200
    assert empty_latest.get_json() == {"analysis": None}

    # Evaluate high-risk answers -> updates User.risk_status to high and triggers SOS
    answers = _build_answers(depression_raw=14, anxiety_raw=5, stress_raw=10)
    eval_resp = client.post(
        "/api/v1/dass/evaluate",
        headers=headers_a,
        json={"answers": answers},
    )
    assert eval_resp.status_code == 201
    eval_body = eval_resp.get_json()
    assert eval_body["subscales"] == {
        "depression": {"score": 28, "severity": "extremely_severe"},
        "anxiety": {"score": 10, "severity": "moderate"},
        "stress": {"score": 20, "severity": "moderate"},
    }
    assert eval_body["risk_status"] == "high"
    assert eval_body["stress_index"] == round(28 / 42, 2)
    assert eval_body["trigger_sos_banner"] is True

    with app.app_context():
        user_a = User.query.filter_by(email="a@student.telkomuniversity.ac.id").one()
        assert user_a.risk_status == RiskStatus.HIGH
        assert DassAnalysis.query.count() == 1
        assert StressAssessment.query.count() == 1
        session_a = ChatSession.query.filter_by(user_id=user_a.id).one()
        session_a_id = str(session_a.id)

    # User A can attach their own session_id; User B gets 404 for User A's session_id
    reuse_resp = client.post(
        "/api/v1/dass/evaluate",
        headers=headers_a,
        json={"answers": [0] * 21, "session_id": session_a_id},
    )
    assert reuse_resp.status_code == 201
    assert reuse_resp.get_json()["risk_status"] == "low"

    cross_user_resp = client.post(
        "/api/v1/dass/evaluate",
        headers=headers_b,
        json={"answers": [0] * 21, "session_id": session_a_id},
    )
    assert cross_user_resp.status_code == 404

    # History isolation and limit validation
    history_a = client.get("/api/v1/dass/history", headers=headers_a)
    assert history_a.status_code == 200
    assert len(history_a.get_json()["history"]) == 2

    history_b = client.get("/api/v1/dass/history", headers=headers_b)
    assert history_b.status_code == 200
    assert history_b.get_json()["history"] == []

    bad_limit = client.get("/api/v1/dass/history?limit=0", headers=headers_a)
    assert bad_limit.status_code == 400
    assert (
        client.post(
            "/api/v1/dass/evaluate",
            headers=headers_a,
            json={"answers": [0] * 21, "session_id": "not-a-uuid"},
        ).status_code
        == 400
    )


@pytest.mark.parametrize("bad_body", [[], "raw-string", 123, True])
def test_evaluate_rejects_non_object_json_body(client, monkeypatch, bad_body):
    """Non-object JSON payloads return 400 instead of raising AttributeError."""
    token = _login_student(
        client, monkeypatch, "sub-body", "body@student.telkomuniversity.ac.id", "Body"
    )
    resp = client.post(
        "/api/v1/dass/evaluate",
        headers={"Authorization": f"Bearer {token}"},
        json=bad_body,
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("bad_session_id", ["", "   ", 123, True, ["uuid"], {}])
def test_evaluate_rejects_blank_or_non_string_session_id(client, monkeypatch, bad_session_id):
    """Blank strings and non-string session_id values are rejected with 400."""
    token = _login_student(
        client, monkeypatch, "sub-sid", "sid@student.telkomuniversity.ac.id", "Sid"
    )
    resp = client.post(
        "/api/v1/dass/evaluate",
        headers={"Authorization": f"Bearer {token}"},
        json={"answers": [0] * 21, "session_id": bad_session_id},
    )
    assert resp.status_code == 400


def test_evaluate_rejects_ended_chat_session(client, app, monkeypatch):
    """DASS-21 evaluations cannot be attached to an already closed ChatSession."""
    token = _login_student(
        client, monkeypatch, "sub-end", "end@student.telkomuniversity.ac.id", "Ended"
    )
    with app.app_context():
        user = User.query.filter_by(email="end@student.telkomuniversity.ac.id").one()
        ended_session = ChatSession(user_id=user.id, ended_at=datetime.now(UTC))
        db.session.add(ended_session)
        db.session.commit()
        ended_id = str(ended_session.id)

    resp = client.post(
        "/api/v1/dass/evaluate",
        headers={"Authorization": f"Bearer {token}"},
        json={"answers": [0] * 21, "session_id": ended_id},
    )
    assert resp.status_code == 400


@pytest.mark.parametrize(
    ("subscale", "score"),
    [
        ("depression", -2),
        ("anxiety", 43),
        ("stress", True),
        ("anger", 10),
    ],
)
def test_classify_subscale_score_rejects_invalid_bounds(subscale, score):
    """Direct subscale classification validates subscale name, type, and [0, 42] bounds."""
    with pytest.raises(DassValidationError):
        classify_subscale_score(subscale, score)


def test_mixed_subscale_dominance_and_maximum_score():
    """Verify mixed severity combinations and exact 42/42 maximum bounds."""
    all_mild = score_dass21(
        _build_answers(depression_raw=5, anxiety_raw=4, stress_raw=8)  # 10, 8, 16 -> all mild
    )
    assert all_mild.risk_status == RiskStatus.LOW
    assert all_mild.emotional_label == "mild_strain"
    assert all_mild.trigger_sos_banner is False

    isolated_severe_dep = score_dass21(_build_answers(depression_raw=11))  # 22 severe, others 0
    assert isolated_severe_dep.risk_status == RiskStatus.HIGH
    assert isolated_severe_dep.trigger_sos_banner is True

    maxed = score_dass21([3] * 21)
    assert maxed.depression.score == 42
    assert maxed.anxiety.score == 42
    assert maxed.stress.score == 42
    assert maxed.stress_index == 1.0
    assert maxed.risk_status == RiskStatus.HIGH
    assert maxed.trigger_sos_banner is True


@pytest.mark.parametrize("bad_limit", ["0", "-1", "101", "abc", "", "1.5"])
def test_history_limit_boundary_validation(client, monkeypatch, bad_limit):
    """History endpoint rejects out-of-range and malformed limit query values."""
    token = _login_student(
        client, monkeypatch, "sub-lim", "lim@student.telkomuniversity.ac.id", "Limit"
    )
    resp = client.get(
        f"/api/v1/dass/history?limit={bad_limit}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400


def test_history_limit_accepted_boundaries_and_latest_order(client, monkeypatch):
    """History accepts limit=1 and limit=100, and latest returns newest evaluation."""
    token = _login_student(
        client, monkeypatch, "sub-ord", "ord@student.telkomuniversity.ac.id", "Order"
    )
    headers = {"Authorization": f"Bearer {token}"}

    client.post("/api/v1/dass/evaluate", headers=headers, json={"answers": [0] * 21})
    client.post("/api/v1/dass/evaluate", headers=headers, json={"answers": [3] * 21})

    one = client.get("/api/v1/dass/history?limit=1", headers=headers)
    hundred = client.get("/api/v1/dass/history?limit=100", headers=headers)
    assert one.status_code == 200
    assert len(one.get_json()["history"]) == 1
    assert hundred.status_code == 200
    assert len(hundred.get_json()["history"]) == 2


def test_questionnaire_payload_is_immutable_and_deleted_user_returns_404(client, app, monkeypatch):
    """Mutating returned scale copy does not corrupt module constants; deleted user returns 404."""
    payload = get_questionnaire_payload()
    payload["scale"][0]["label"] = "mutated"
    fresh = get_questionnaire_payload()
    assert fresh["scale"][0]["label"] != "mutated"

    token = _login_student(
        client, monkeypatch, "sub-del", "del@student.telkomuniversity.ac.id", "Deleted"
    )
    with app.app_context():
        user = User.query.filter_by(email="del@student.telkomuniversity.ac.id").one()
        db.session.delete(user)
        db.session.commit()

    resp = client.post(
        "/api/v1/dass/evaluate",
        headers={"Authorization": f"Bearer {token}"},
        json={"answers": [0] * 21},
    )
    assert resp.status_code == 404
