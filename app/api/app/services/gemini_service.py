"""Gemini API integration for the Shirley AI Companion, crisis guardrails, and embeddings."""

import logging
import re
from functools import lru_cache
from pathlib import Path

from flask import current_app
from google import genai
from google.genai import types

from ..models.chat import EMBEDDING_DIMENSION
from ..models.user import RiskStatus

logger = logging.getLogger(__name__)

PROMPT_FILE = Path(__file__).resolve().parent.parent / "prompts" / "shirley_system.md"


@lru_cache(maxsize=1)
def load_shirley_system_prompt() -> str:
    """Load Shirley's base system prompt from prompts/shirley_system.md."""
    return PROMPT_FILE.read_text(encoding="utf-8").strip()


CRISIS_FALLBACK_REPLY = (
    "Aku mendengar bahwa kamu sedang melalui masa yang sangat berat, dan keselamatanmu adalah "
    "hal terpenting saat ini. Kamu tidak harus menghadapi ini sendirian. Tolong segera tekan "
    "tombol SOS (Panic Button) untuk menghubungi Layanan Konseling Telkom University Surabaya "
    "atau hotline SEJIWA 119 agar kamu bisa langsung terhubung dengan pendamping profesional."
)

OFFLINE_FALLBACK_REPLY = (
    "Hai, aku Shirley. Aku mendengarkan ceritamu. Saat ini koneksi ke layanan AI sedang "
    "mengalami kendala sementara, tetapi pesanmu tetap tersimpan dengan aman. Sambil menunggu, "
    "kamu bisa mencoba Latihan Nafas di menu Relaksasi atau mencatat agendamu."
)

CRISIS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bbunuh\s+diri\b", re.IGNORECASE),
    re.compile(r"\bmengakhiri\s+hidup\b", re.IGNORECASE),
    re.compile(r"\bmenyakiti\s+diri\b", re.IGNORECASE),
    re.compile(r"\bingin\s+mati\b", re.IGNORECASE),
    re.compile(r"\bpengen\s+mati\b", re.IGNORECASE),
    re.compile(r"\btidak\s+ingin\s+hidup\b", re.IGNORECASE),
    re.compile(r"\bgak\s+pengen\s+hidup\b", re.IGNORECASE),
    re.compile(r"\bsuicide\b", re.IGNORECASE),
    re.compile(r"\bkill\s+myself\b", re.IGNORECASE),
    re.compile(r"\bself[\s-]+harm\b", re.IGNORECASE),
)

ACADEMIC_KEYWORDS = (
    "tugas",
    "deadline",
    "uts",
    "uas",
    "skripsi",
    "kuliah",
    "belajar",
    "fokus",
    "presentasi",
    "proyek",
)

GROUNDING_KEYWORDS = (
    "panik",
    "overthinking",
    "gemetar",
    "deg-degan",
    "pikiran kacau",
)

SLEEP_RELAX_KEYWORDS = (
    "tidur",
    "insomnia",
    "begadang",
    "ngantuk",
    "lelah",
    "capek",
)

SAFETY_SETTINGS: list[types.SafetySetting] = [
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
]


def detect_crisis_signal(text: str) -> bool:
    """Detect explicit crisis or self-harm indicators using deterministic rules."""
    cleaned = text.strip()
    if not cleaned:
        return False
    return any(pattern.search(cleaned) for pattern in CRISIS_PATTERNS)


def suggest_coping_technique(
    text: str,
    risk_status: RiskStatus,
    crisis_detected: bool,
) -> str:
    """Recommend a coping action aligned with crisis, risk status, and message context."""
    if crisis_detected or risk_status == RiskStatus.HIGH:
        return "Hubungi Konseling / SOS"
    lowered = text.lower()
    if any(keyword in lowered for keyword in GROUNDING_KEYWORDS):
        return "Grounding 5-4-3-2-1"
    if any(keyword in lowered for keyword in ACADEMIC_KEYWORDS):
        return "Pomodoro"
    if any(keyword in lowered for keyword in SLEEP_RELAX_KEYWORDS):
        return "Menu Relaksasi"
    return "Latihan Nafas"


def build_system_instruction(
    risk_status: RiskStatus,
    past_memories: list[str] | None = None,
) -> str:
    """Compose Shirley's system prompt enriched with user risk context and semantic memories."""
    sections = [
        load_shirley_system_prompt(),
        f"Status risiko DASS-21 pengguna saat ini: {risk_status.value}.",
    ]
    if past_memories:
        formatted = "\n".join(f"- {item[:300]}" for item in past_memories[:3] if item.strip())
        if formatted:
            sections.append(
                "Konteks percakapan terdahulu yang relevan (gunakan secara alami tanpa "
                f"menyebut basis data):\n{formatted}"
            )
    return "\n\n".join(sections)


class GeminiService:
    """Wrapper around google-genai SDK for Shirley chat responses and embeddings."""

    def _create_client(self) -> genai.Client | None:
        api_key = (current_app.config.get("GEMINI_API_KEY") or "").strip()
        if not api_key:
            return None
        return genai.Client(api_key=api_key)

    def generate_shirley_reply(
        self,
        user_message: str,
        *,
        risk_status: RiskStatus = RiskStatus.LOW,
        history: list[dict[str, str]] | None = None,
        past_memories: list[str] | None = None,
    ) -> str:
        """Generate an empathetic reply from Shirley with deterministic crisis & error fallbacks."""
        if detect_crisis_signal(user_message):
            return CRISIS_FALLBACK_REPLY

        client = self._create_client()
        if client is None:
            return OFFLINE_FALLBACK_REPLY

        contents: list[types.Content] = []
        for turn in history or []:
            content_text = (turn.get("content") or "").strip()
            if not content_text:
                continue
            role = "model" if turn.get("sender") == "shirley" else "user"
            contents.append(
                types.Content(
                    role=role,
                    parts=[types.Part.from_text(text=content_text)],
                )
            )
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_message.strip())],
            )
        )

        system_instruction = build_system_instruction(
            risk_status=risk_status,
            past_memories=past_memories,
        )

        try:
            response = client.models.generate_content(
                model=current_app.config.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.7,
                    top_p=0.95,
                    safety_settings=SAFETY_SETTINGS,
                ),
            )
            reply_text = (response.text or "").strip()
            return reply_text or OFFLINE_FALLBACK_REPLY
        except Exception as exc:
            logger.warning("Gemini generate_content failed: %s", exc)
            return OFFLINE_FALLBACK_REPLY

    def embed_text(self, text: str) -> list[float] | None:
        """Generate a 768-dimensional embedding vector, returning None on error."""
        cleaned = text.strip()
        if not cleaned:
            return None

        client = self._create_client()
        if client is None:
            return None

        try:
            result = client.models.embed_content(
                model=current_app.config.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
                contents=cleaned,
                config=types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIMENSION),
            )
        except Exception as exc:
            logger.warning("Gemini embed_content failed: %s", exc)
            return None

        if not result.embeddings or result.embeddings[0].values is None:
            return None

        values = [float(val) for val in result.embeddings[0].values]
        if len(values) != EMBEDDING_DIMENSION:
            logger.warning(
                "Unexpected embedding dimension %s (expected %s)",
                len(values),
                EMBEDDING_DIMENSION,
            )
            return None
        return values
