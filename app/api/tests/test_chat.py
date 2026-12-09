"""Tests for Shirley AI Companion, Gemini service, pgvector memory, and chat routes."""

from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models.chat import EMBEDDING_DIMENSION, ChatSession, Message, MessageEmbedding
from app.models.user import RiskStatus, User
from app.services.auth_service import create_spesialis
from app.services.gemini_service import (
    CRISIS_FALLBACK_REPLY,
    OFFLINE_FALLBACK_REPLY,
    GeminiService,
    build_system_instruction,
    detect_crisis_signal,
    load_shirley_system_prompt,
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


def _create_session(client, headers: dict[str, str]) -> str:
    resp = client.post("/api/v1/chat/sessions", headers=headers)
    assert resp.status_code == 201
    return resp.get_json()["session"]["id"]


def test_chat_endpoints_require_mahasiswa_role(client, app):
    """Unauthenticated and specialist users cannot access student chat endpoints."""
    assert client.get("/api/v1/chat/sessions").status_code == 401
    assert client.post("/api/v1/chat/sessions").status_code == 401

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
    assert client.get("/api/v1/chat/sessions", headers=spec_headers).status_code == 403
    assert client.post("/api/v1/chat/sessions", headers=spec_headers).status_code == 403


@pytest.mark.parametrize("bad_body", [[], "raw-text", 123, True])
def test_send_message_rejects_non_object_json_body(client, monkeypatch, bad_body):
    """Non-object JSON bodies return 400 cleanly."""
    token = _login_student(
        client, monkeypatch, "sub-cbody", "cbody@student.telkomuniversity.ac.id", "CBody"
    )
    headers = {"Authorization": f"Bearer {token}"}
    session_id = _create_session(client, headers)

    resp = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json=bad_body,
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("bad_content", [None, "", "   ", 123, True, ["hi"], "a" * 4001])
def test_send_message_rejects_invalid_content(client, monkeypatch, bad_content):
    """Blank, non-string, and >4000 char message content is rejected with 400."""
    token = _login_student(
        client, monkeypatch, "sub-ccontent", "ccontent@student.telkomuniversity.ac.id", "CContent"
    )
    headers = {"Authorization": f"Bearer {token}"}
    session_id = _create_session(client, headers)

    resp = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": bad_content},
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("bad_media_type", ["", "   ", "audio", 123, True])
def test_send_message_rejects_invalid_media_type(client, monkeypatch, bad_media_type):
    """Invalid media_type values return 400; valid text and voice_transcript succeed."""
    token = _login_student(
        client, monkeypatch, "sub-cmedia", "cmedia@student.telkomuniversity.ac.id", "CMedia"
    )
    headers = {"Authorization": f"Bearer {token}"}
    session_id = _create_session(client, headers)

    bad = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "Halo Shirley", "media_type": bad_media_type},
    )
    assert bad.status_code == 400

    voice_ok = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "Aku lagi overthinking berat", "media_type": "voice_transcript"},
    )
    assert voice_ok.status_code == 201
    assert voice_ok.get_json()["user_message"]["media_type"] == "voice_transcript"
    assert voice_ok.get_json()["recommended_coping"] == "Grounding 5-4-3-2-1"


def test_ended_session_rejects_messages_and_end_is_idempotent(client, monkeypatch):
    """Closing a session blocks future messages while preserving original ended_at."""
    token = _login_student(
        client, monkeypatch, "sub-cend", "cend@student.telkomuniversity.ac.id", "CEnd"
    )
    headers = {"Authorization": f"Bearer {token}"}
    session_id = _create_session(client, headers)

    end_first = client.post(f"/api/v1/chat/sessions/{session_id}/end", headers=headers)
    assert end_first.status_code == 200
    first_ended_at = end_first.get_json()["session"]["ended_at"]
    assert first_ended_at is not None

    end_second = client.post(f"/api/v1/chat/sessions/{session_id}/end", headers=headers)
    assert end_second.status_code == 200
    assert end_second.get_json()["session"]["ended_at"] == first_ended_at

    send_after = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "Masih boleh kirim?"},
    )
    assert send_after.status_code == 400


def test_chat_cross_user_isolation(client, monkeypatch):
    """Students cannot read, message, or close another student's chat session."""
    token_a = _login_student(
        client, monkeypatch, "sub-ca", "ca@student.telkomuniversity.ac.id", "Student CA"
    )
    token_b = _login_student(
        client, monkeypatch, "sub-cb", "cb@student.telkomuniversity.ac.id", "Student CB"
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    session_a = _create_session(client, headers_a)
    assert (
        client.get(f"/api/v1/chat/sessions/{session_a}/messages", headers=headers_b).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/chat/sessions/{session_a}/messages",
            headers=headers_b,
            json={"content": "Intip pesan"},
        ).status_code
        == 404
    )
    assert (
        client.post(f"/api/v1/chat/sessions/{session_a}/end", headers=headers_b).status_code == 404
    )


def test_gemini_offline_error_and_empty_response_fallbacks(client, app, monkeypatch):
    """Missing key, SDK errors, and empty replies degrade gracefully without 500."""
    token = _login_student(
        client, monkeypatch, "sub-cfall", "cfall@student.telkomuniversity.ac.id", "Fallback"
    )
    headers = {"Authorization": f"Bearer {token}"}
    session_id = _create_session(client, headers)

    # 1. Missing GEMINI_API_KEY
    no_key = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "Aku lagi butuh teman cerita"},
    )
    assert no_key.status_code == 201
    assert no_key.get_json()["shirley_message"]["content"] == OFFLINE_FALLBACK_REPLY

    # 2. SDK raises an exception
    class _BrokenModels:
        def generate_content(self, **_kwargs):
            raise RuntimeError("Upstream timeout")

        def embed_content(self, **_kwargs):
            raise RuntimeError("Embedding timeout")

    app.config["GEMINI_API_KEY"] = "test-key"
    monkeypatch.setattr(
        "app.services.gemini_service.genai.Client",
        lambda api_key: SimpleNamespace(models=_BrokenModels()),
    )
    errored = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "Aku bingung tugas menumpuk"},
    )
    assert errored.status_code == 201
    body = errored.get_json()
    assert body["shirley_message"]["content"] == OFFLINE_FALLBACK_REPLY
    assert body["recommended_coping"] == "Pomodoro"

    # 3. Empty/blocked text response from SDK
    service = GeminiService()
    monkeypatch.setattr(
        "app.services.gemini_service.genai.Client",
        lambda api_key: SimpleNamespace(
            models=SimpleNamespace(generate_content=lambda **_kw: SimpleNamespace(text="   "))
        ),
    )
    with app.app_context():
        assert service.generate_shirley_reply("Halo") == OFFLINE_FALLBACK_REPLY


def test_gemini_prompt_injection_and_embedding_persistence(client, app, monkeypatch):
    """Verify Shirley passes history, risk_status, memories, temperature=0.7, and stores embeddings."""
    captured: dict = {}

    class _FakeModels:
        def generate_content(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                text="Aku mengerti rasanya dikejar UTS. Yuk coba teknik Pomodoro 25 menit dulu."
            )

        def embed_content(self, **_kwargs):
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1] * EMBEDDING_DIMENSION)])

    app.config["GEMINI_API_KEY"] = "test-gemini-key"
    monkeypatch.setattr(
        "app.services.gemini_service.genai.Client",
        lambda api_key: SimpleNamespace(models=_FakeModels()),
    )

    token = _login_student(
        client, monkeypatch, "sub-cgem", "cgem@student.telkomuniversity.ac.id", "GeminiUser"
    )
    headers = {"Authorization": f"Bearer {token}"}
    session_id = _create_session(client, headers)

    # First turn
    first = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "Besok ada UTS, aku kewalahan"},
    )
    assert first.status_code == 201
    assert first.get_json()["recommended_coping"] == "Pomodoro"
    assert captured["config"].temperature == 0.7
    assert captured["config"].top_p == 0.95
    assert "Status risiko DASS-21 pengguna saat ini: low." in captured["config"].system_instruction

    # Second turn should include first conversation turns in history
    second = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "Makasih Shirley"},
    )
    assert second.status_code == 201
    assert len(captured["contents"]) == 3  # 1 prior user + 1 prior shirley + 1 current user

    with app.app_context():
        assert Message.query.count() == 4
        assert MessageEmbedding.query.count() == 2


@pytest.mark.parametrize(
    "crisis_text",
    [
        "Aku capek dan rasanya ingin bunuh diri aja",
        "Kadang kepikiran untuk mengakhiri hidup",
        "Aku takut mulai menyakiti diri sendiri",
        "I keep thinking about self-harm lately",
    ],
)
def test_crisis_detection_triggers_sos_without_calling_llm(client, app, monkeypatch, crisis_text):
    """Crisis phrases immediately return crisis guidance and trigger SOS banner."""
    assert detect_crisis_signal(crisis_text) is True

    def _fail_if_called(*_args, **_kwargs):
        raise AssertionError("External LLM should not be invoked for crisis fallback")

    app.config["GEMINI_API_KEY"] = "test-key"
    monkeypatch.setattr("app.services.gemini_service.genai.Client", _fail_if_called)

    token = _login_student(
        client, monkeypatch, "sub-crisis", "crisis@student.telkomuniversity.ac.id", "Crisis"
    )
    headers = {"Authorization": f"Bearer {token}"}
    session_id = _create_session(client, headers)

    resp = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": crisis_text},
    )
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["crisis_detected"] is True
    assert data["trigger_sos_banner"] is True
    assert data["recommended_coping"] == "Hubungi Konseling / SOS"
    assert data["shirley_message"]["content"] == CRISIS_FALLBACK_REPLY


def test_high_risk_user_sos_propagation_and_memory_helper(client, app, monkeypatch):
    """High-risk users get SOS banner even on calm messages; memories enrich system instruction."""
    base_prompt = load_shirley_system_prompt()
    assert "Shirley" in base_prompt
    assert "Telkom University Surabaya" in base_prompt
    assert "Grounding 5-4-3-2-1" in base_prompt
    assert "Cognitive Reframing" in base_prompt

    instruction = build_system_instruction(
        RiskStatus.HIGH,
        past_memories=["Minggu lalu sulit tidur menjelang presentasi"],
    )
    assert "high" in instruction
    assert "Minggu lalu sulit tidur" in instruction

    token = _login_student(
        client, monkeypatch, "sub-chigh", "chigh@student.telkomuniversity.ac.id", "HighRisk"
    )
    headers = {"Authorization": f"Bearer {token}"}
    with app.app_context():
        user = User.query.filter_by(email="chigh@student.telkomuniversity.ac.id").one()
        user.risk_status = RiskStatus.HIGH
        db.session.commit()

    session_id = _create_session(client, headers)
    resp = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "Hari ini agak tenang sedikit"},
    )
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["crisis_detected"] is False
    assert data["trigger_sos_banner"] is True
    assert data["recommended_coping"] == "Hubungi Konseling / SOS"


def test_chat_pagination_limits_max_length_and_deleted_user(client, app, monkeypatch):
    """Verify exact 4000-char content boundary, limit bounds, and deleted-user 404."""
    token = _login_student(
        client, monkeypatch, "sub-clim", "clim@student.telkomuniversity.ac.id", "ChatLimit"
    )
    headers = {"Authorization": f"Bearer {token}"}
    session_id = _create_session(client, headers)

    # Exact 4000-char message succeeds
    exact_max = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={"content": "x" * 4000},
    )
    assert exact_max.status_code == 201

    for bad_limit in ("0", "-1", "101", "abc", ""):
        assert (
            client.get(f"/api/v1/chat/sessions?limit={bad_limit}", headers=headers).status_code
            == 400
        )

    for bad_msg_limit in ("0", "-1", "201", "abc", ""):
        assert (
            client.get(
                f"/api/v1/chat/sessions/{session_id}/messages?limit={bad_msg_limit}",
                headers=headers,
            ).status_code
            == 400
        )

    msgs = client.get(f"/api/v1/chat/sessions/{session_id}/messages?limit=1", headers=headers)
    assert msgs.status_code == 200
    assert len(msgs.get_json()["messages"]) == 1

    # Deleted user JWT cleanly returns 404
    with app.app_context():
        user = User.query.filter_by(email="clim@student.telkomuniversity.ac.id").one()
        db.session.delete(user)
        db.session.commit()

    assert client.post("/api/v1/chat/sessions", headers=headers).status_code == 404
    assert (
        client.post(
            f"/api/v1/chat/sessions/{session_id}/messages",
            headers=headers,
            json={"content": "hello"},
        ).status_code
        == 404
    )
    assert db.session.query(ChatSession).count() == 0
