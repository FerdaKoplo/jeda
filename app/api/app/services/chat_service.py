"""Chat session and Shirley conversational interaction service."""

import contextlib
import uuid
from datetime import UTC, datetime

from ..extensions import db
from ..models.chat import ChatSession, MediaSource, Message
from ..models.user import RiskStatus, User
from .embedding_service import search_similar_messages, store_message_embedding
from .gemini_service import (
    CRISIS_FALLBACK_REPLY,
    GeminiService,
    detect_crisis_signal,
    suggest_coping_technique,
)

MAX_MESSAGE_LENGTH = 4000
MAX_HISTORY_TURNS = 12

gemini_service = GeminiService()


class ChatValidationError(ValueError):
    """Raised when chat input fields or query parameters fail validation."""


class ChatNotFoundError(LookupError):
    """Raised when a requested chat session or user does not exist."""


def _validate_limit(limit: object, *, max_limit: int) -> int:
    """Validate bounded integer pagination limits."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > max_limit:
        raise ChatValidationError(f"limit must be between 1 and {max_limit}.")
    return limit


def _validate_message_content(raw_content: object) -> str:
    """Validate non-empty string message content within maximum length."""
    if not isinstance(raw_content, str) or not raw_content.strip():
        raise ChatValidationError("content is required.")
    cleaned = raw_content.strip()
    if len(cleaned) > MAX_MESSAGE_LENGTH:
        raise ChatValidationError(f"content must be at most {MAX_MESSAGE_LENGTH} characters.")
    return cleaned


def _validate_media_type(raw_media_type: object) -> MediaSource:
    """Validate optional media_type ('text' or 'voice_transcript')."""
    if raw_media_type is None:
        return MediaSource.TEXT
    if not isinstance(raw_media_type, str) or not raw_media_type.strip():
        allowed = ", ".join(item.value for item in MediaSource)
        raise ChatValidationError(f"media_type must be one of: {allowed}.")
    try:
        return MediaSource(raw_media_type.strip().lower())
    except ValueError as exc:
        allowed = ", ".join(item.value for item in MediaSource)
        raise ChatValidationError(f"media_type must be one of: {allowed}.") from exc


def list_sessions_for_user(user_id: uuid.UUID, limit: int = 20) -> list[ChatSession]:
    """Return chat sessions owned by the student ordered newest first."""
    bounded = _validate_limit(limit, max_limit=100)
    return (
        ChatSession.query.filter_by(user_id=user_id)
        .order_by(ChatSession.started_at.desc(), ChatSession.id.desc())
        .limit(bounded)
        .all()
    )


def create_session_for_user(user_id: uuid.UUID) -> ChatSession:
    """Create a new chat session for an existing student."""
    user = db.session.get(User, user_id)
    if user is None:
        raise ChatNotFoundError("User not found.")

    session = ChatSession(user_id=user_id)
    db.session.add(session)
    db.session.commit()
    return session


def get_session_for_user(user_id: uuid.UUID, session_id: uuid.UUID) -> ChatSession:
    """Fetch a chat session owned by the student or raise ChatNotFoundError."""
    session = ChatSession.query.filter_by(id=session_id, user_id=user_id).first()
    if session is None:
        raise ChatNotFoundError("Chat session not found.")
    return session


def end_session_for_user(user_id: uuid.UUID, session_id: uuid.UUID) -> ChatSession:
    """Idempotently mark a student's chat session as ended."""
    session = get_session_for_user(user_id, session_id)
    if session.ended_at is None:
        session.ended_at = datetime.now(UTC)
        db.session.commit()
    return session


def list_messages_for_session(
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    limit: int = 50,
) -> list[Message]:
    """List chronological messages inside an owned chat session."""
    bounded = _validate_limit(limit, max_limit=200)
    session = get_session_for_user(user_id, session_id)
    return (
        Message.query.filter_by(session_id=session.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .limit(bounded)
        .all()
    )


def _fetch_recent_history(session_id: uuid.UUID) -> list[dict[str, str]]:
    """Return the latest turns in chronological order for prompt context."""
    rows = (
        Message.query.filter_by(session_id=session_id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(MAX_HISTORY_TURNS)
        .all()
    )
    rows.reverse()
    return [{"sender": item.sender, "content": item.content} for item in rows]


def _retrieve_and_store_memory(
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    user_message_id: uuid.UUID,
    content: str,
) -> list[str]:
    """Best-effort pgvector memory lookup and embedding persistence."""
    vector = gemini_service.embed_text(content)
    if vector is None:
        return []

    memories: list[str] = []
    if db.engine.dialect.name == "postgresql":
        with contextlib.suppress(Exception):
            similar = search_similar_messages(
                user_id=user_id,
                query_embedding=vector,
                limit=3,
                exclude_session_id=session_id,
            )
            memories = [msg.content for msg, _dist in similar]

    with contextlib.suppress(Exception), db.session.begin_nested():
        store_message_embedding(user_message_id, vector, commit=False)
        db.session.flush()

    return memories


def send_message_to_shirley(
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    payload: dict,
) -> dict:
    """Persist a user message, retrieve semantic memory, generate Shirley's reply, and log it."""
    user = db.session.get(User, user_id)
    if user is None:
        raise ChatNotFoundError("User not found.")

    session = get_session_for_user(user_id, session_id)
    if session.ended_at is not None:
        raise ChatValidationError("Cannot send messages to an ended chat session.")

    content = _validate_message_content(payload.get("content"))
    media_type = _validate_media_type(payload.get("media_type"))
    history = _fetch_recent_history(session.id)

    user_message = Message(
        session_id=session.id,
        sender="user",
        content=content,
        media_type=media_type,
    )
    db.session.add(user_message)
    db.session.flush()

    crisis_detected = detect_crisis_signal(content)
    if crisis_detected:
        memories = []
        reply_text = CRISIS_FALLBACK_REPLY
    else:
        memories = _retrieve_and_store_memory(
            user_id=user_id,
            session_id=session.id,
            user_message_id=user_message.id,
            content=content,
        )
        reply_text = gemini_service.generate_shirley_reply(
            content,
            risk_status=user.risk_status,
            history=history,
            past_memories=memories,
        )

    shirley_message = Message(
        session_id=session.id,
        sender="shirley",
        content=reply_text,
        media_type=MediaSource.TEXT,
    )
    db.session.add(shirley_message)
    db.session.commit()

    trigger_sos_banner = crisis_detected or user.risk_status == RiskStatus.HIGH
    recommended_coping = suggest_coping_technique(
        content,
        risk_status=user.risk_status,
        crisis_detected=crisis_detected,
    )

    return {
        "user_message": user_message.to_dict(),
        "shirley_message": shirley_message.to_dict(),
        "crisis_detected": crisis_detected,
        "trigger_sos_banner": trigger_sos_banner,
        "recommended_coping": recommended_coping,
        "memories_used_count": len(memories),
    }


def serialize_session(session: ChatSession) -> dict:
    """Serialize ChatSession entity into JSON-friendly dict."""
    return {
        "id": str(session.id),
        "user_id": str(session.user_id),
        "started_at": session.started_at.isoformat() if session.started_at else None,
        "ended_at": session.ended_at.isoformat() if session.ended_at else None,
    }
