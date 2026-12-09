"""Rule-based DASS-21 psychometric scoring, risk classification, and history service."""

import uuid
from dataclasses import dataclass
from typing import Literal

from ..extensions import db
from ..models.assessment import DassAnalysis, StressPrediction
from ..models.chat import ChatSession
from ..models.user import RiskStatus, User

Subscale = Literal["depression", "anxiety", "stress"]

MIN_ITEM_SCORE = 0
MAX_ITEM_SCORE = 3
EXPECTED_ITEM_COUNT = 21
MAX_SUBSCALE_SCORE = 42

ANSWER_SCALE: tuple[dict[str, int | str], ...] = (
    {"value": 0, "label": "Tidak sesuai dengan saya sama sekali"},
    {"value": 1, "label": "Sesuai dengan saya sampai tingkat tertentu"},
    {"value": 2, "label": "Sesuai dengan saya sampai batas yang dapat dipertimbangkan"},
    {"value": 3, "label": "Sangat sesuai dengan saya"},
)


@dataclass(frozen=True)
class DassQuestion:
    """Single validated Indonesian DASS-21 questionnaire item."""

    number: int
    subscale: Subscale
    text: str


@dataclass(frozen=True)
class SeverityBand:
    """Inclusive upper bound for a doubled DASS-21 subscale severity level."""

    max_score: int | None
    label: str


@dataclass(frozen=True)
class SubscaleResult:
    """Doubled score and clinical severity label for one DASS-21 subscale."""

    score: int
    severity: str


@dataclass(frozen=True)
class DassEvaluationResult:
    """Complete rule-based evaluation output from a 21-item DASS-21 submission."""

    depression: SubscaleResult
    anxiety: SubscaleResult
    stress: SubscaleResult
    risk_status: RiskStatus
    emotional_label: str
    predicted_stress_level: float
    recommendation: str
    trigger_sos_banner: bool


# Standard Indonesian DASS-21 item mapping (Lovibond & Lovibond, 1995).
DASS21_ITEMS: tuple[DassQuestion, ...] = (
    DassQuestion(1, "stress", "Saya merasa sulit untuk beristirahat."),
    DassQuestion(2, "anxiety", "Saya merasa bibir saya sering kering."),
    DassQuestion(3, "depression", "Saya sama sekali tidak dapat merasakan perasaan positif."),
    DassQuestion(
        4,
        "anxiety",
        "Saya mengalami kesulitan bernapas (misalnya napas cepat atau terengah-engah tanpa aktivitas fisik).",
    ),
    DassQuestion(5, "depression", "Saya merasa sulit untuk memulai melakukan sesuatu."),
    DassQuestion(6, "stress", "Saya cenderung bereaksi berlebihan terhadap suatu situasi."),
    DassQuestion(7, "anxiety", "Saya merasa gemetar (misalnya pada tangan)."),
    DassQuestion(8, "stress", "Saya merasa telah menghabiskan banyak energi untuk merasa cemas."),
    DassQuestion(
        9,
        "anxiety",
        "Saya khawatir terhadap situasi di mana saya mungkin panik dan mempermalukan diri sendiri.",
    ),
    DassQuestion(
        10, "depression", "Saya merasa tidak ada hal yang dapat saya harapkan di masa depan."
    ),
    DassQuestion(11, "stress", "Saya merasa diri saya mudah gelisah."),
    DassQuestion(12, "stress", "Saya merasa sulit untuk bersantai."),
    DassQuestion(13, "depression", "Saya merasa sedih dan tertekan."),
    DassQuestion(
        14,
        "stress",
        "Saya tidak dapat memaklumi hal apa pun yang menghalangi saya menyelesaikan apa yang sedang saya lakukan.",
    ),
    DassQuestion(15, "anxiety", "Saya merasa hampir panik."),
    DassQuestion(16, "depression", "Saya tidak mampu merasa antusias terhadap hal apa pun."),
    DassQuestion(17, "depression", "Saya merasa diri saya tidak berharga sebagai seseorang."),
    DassQuestion(18, "stress", "Saya merasa agak mudah tersinggung."),
    DassQuestion(
        19,
        "anxiety",
        "Saya menyadari kerja jantung saya walaupun tidak sedang melakukan aktivitas fisik.",
    ),
    DassQuestion(20, "anxiety", "Saya merasa takut tanpa alasan yang jelas."),
    DassQuestion(21, "depression", "Saya merasa hidup ini tidak berarti."),
)

# Doubled DASS-21 severity thresholds aligned with DASS-42 cutoffs.
SUBSCALE_BANDS: dict[Subscale, tuple[SeverityBand, ...]] = {
    "depression": (
        SeverityBand(9, "normal"),
        SeverityBand(13, "mild"),
        SeverityBand(20, "moderate"),
        SeverityBand(27, "severe"),
        SeverityBand(None, "extremely_severe"),
    ),
    "anxiety": (
        SeverityBand(7, "normal"),
        SeverityBand(9, "mild"),
        SeverityBand(14, "moderate"),
        SeverityBand(19, "severe"),
        SeverityBand(None, "extremely_severe"),
    ),
    "stress": (
        SeverityBand(14, "normal"),
        SeverityBand(18, "mild"),
        SeverityBand(25, "moderate"),
        SeverityBand(33, "severe"),
        SeverityBand(None, "extremely_severe"),
    ),
}

RISK_RECOMMENDATIONS: dict[str, str] = {
    "distressed": (
        "Tingkat tekanan psikologis terdeteksi tinggi. Disarankan segera menghubungi "
        "layanan konseling Telkom University Surabaya atau profesional psikolog/psikiater, "
        "serta gunakan tombol SOS apabila membutuhkan bantuan segera."
    ),
    "anxious": (
        "Stres akademik berada pada tingkat sedang. Luangkan waktu untuk latihan pernapasan, "
        "pecah tugas menggunakan teknik Pomodoro, dan lanjutkan refleksi bersama Shirley."
    ),
    "mild_strain": (
        "Terdeteksi kelelahan emosional ringan. Jaga jadwal tidur, selingi belajar dengan jeda "
        "relaksasi, dan pantau perubahan suasana hati secara berkala."
    ),
    "stable": (
        "Kondisi emosional saat ini berada pada rentang stabil. Pertahankan pola tidur yang cukup "
        "serta rutinitas manajemen stres mandiri."
    ),
}


class DassValidationError(ValueError):
    """Raised when DASS-21 input answers or parameters fail validation."""


class DassSessionNotFoundError(LookupError):
    """Raised when a referenced chat session does not exist for the user."""


def get_questionnaire_payload() -> dict:
    """Return the validated Indonesian DASS-21 items and answer scale."""
    return {
        "scale": [dict(entry) for entry in ANSWER_SCALE],
        "questions": [
            {"number": item.number, "subscale": item.subscale, "text": item.text}
            for item in DASS21_ITEMS
        ],
    }


def validate_answers(raw_answers: object) -> list[int]:
    """Validate that raw_answers contains exactly 21 integers in [0, 3]."""
    if not isinstance(raw_answers, list) or len(raw_answers) != EXPECTED_ITEM_COUNT:
        raise DassValidationError(
            f"answers must be a list of exactly {EXPECTED_ITEM_COUNT} integers."
        )

    validated: list[int] = []
    for index, value in enumerate(raw_answers, start=1):
        # Reject booleans explicitly because bool is a subclass of int in Python.
        if isinstance(value, bool) or not isinstance(value, int):
            raise DassValidationError(f"answers[{index}] must be an integer between 0 and 3.")
        if value < MIN_ITEM_SCORE or value > MAX_ITEM_SCORE:
            raise DassValidationError(f"answers[{index}] must be between 0 and 3.")
        validated.append(value)
    return validated


def classify_subscale_score(subscale: Subscale, doubled_score: int) -> str:
    """Map a doubled DASS-21 subscale score to its clinical severity label."""
    if subscale not in SUBSCALE_BANDS:
        raise DassValidationError(f"Unsupported subscale: {subscale!r}.")
    if isinstance(doubled_score, bool) or not isinstance(doubled_score, int):
        raise DassValidationError("doubled_score must be an integer.")
    if doubled_score < 0 or doubled_score > MAX_SUBSCALE_SCORE:
        raise DassValidationError(f"doubled_score must be between 0 and {MAX_SUBSCALE_SCORE}.")

    for band in SUBSCALE_BANDS[subscale]:
        if band.max_score is None or doubled_score <= band.max_score:
            return band.label
    return "extremely_severe"


def _compute_subscale(answers: list[int], subscale: Subscale) -> SubscaleResult:
    """Sum items belonging to one subscale and multiply by 2 per DASS-21 standard."""
    raw_sum = sum(
        answers[question.number - 1] for question in DASS21_ITEMS if question.subscale == subscale
    )
    doubled = raw_sum * 2
    return SubscaleResult(
        score=doubled,
        severity=classify_subscale_score(subscale, doubled),
    )


def _derive_overall_risk(
    depression: SubscaleResult,
    anxiety: SubscaleResult,
    stress: SubscaleResult,
) -> tuple[RiskStatus, str, bool]:
    """Derive JEDA risk status, emotional label, and SOS flag from subscale severities."""
    severities = {depression.severity, anxiety.severity, stress.severity}
    if severities & {"severe", "extremely_severe"}:
        return RiskStatus.HIGH, "distressed", True
    if "moderate" in severities:
        return RiskStatus.MODERATE, "anxious", False
    if "mild" in severities:
        return RiskStatus.LOW, "mild_strain", False
    return RiskStatus.LOW, "stable", False


def score_dass21(raw_answers: object) -> DassEvaluationResult:
    """Run pure rule-based DASS-21 scoring and risk classification."""
    validated = validate_answers(raw_answers)
    depression = _compute_subscale(validated, "depression")
    anxiety = _compute_subscale(validated, "anxiety")
    stress = _compute_subscale(validated, "stress")

    risk_status, emotional_label, trigger_sos = _derive_overall_risk(depression, anxiety, stress)
    peak_ratio = max(depression.score, anxiety.score, stress.score) / MAX_SUBSCALE_SCORE
    predicted_stress_level = round(min(1.0, peak_ratio), 2)

    return DassEvaluationResult(
        depression=depression,
        anxiety=anxiety,
        stress=stress,
        risk_status=risk_status,
        emotional_label=emotional_label,
        predicted_stress_level=predicted_stress_level,
        recommendation=RISK_RECOMMENDATIONS[emotional_label],
        trigger_sos_banner=trigger_sos,
    )


def _resolve_session_for_user(
    user_id: uuid.UUID,
    session_id_raw: object,
) -> ChatSession:
    """Fetch an existing active user-owned session or create a new one when omitted."""
    if session_id_raw is None:
        session = ChatSession(user_id=user_id)
        db.session.add(session)
        db.session.flush()
        return session

    if not isinstance(session_id_raw, str) or not session_id_raw.strip():
        raise DassValidationError("session_id must be a valid UUID.")

    try:
        session_uuid = uuid.UUID(session_id_raw.strip())
    except ValueError as exc:
        raise DassValidationError("session_id must be a valid UUID.") from exc

    session = ChatSession.query.filter_by(id=session_uuid, user_id=user_id).first()
    if session is None:
        raise DassSessionNotFoundError("Chat session not found.")
    if session.ended_at is not None:
        raise DassValidationError("Cannot attach evaluation to an ended chat session.")
    return session


def record_dass_evaluation(
    user_id: uuid.UUID,
    raw_answers: object,
    session_id_raw: object = None,
) -> tuple[DassAnalysis, StressPrediction, DassEvaluationResult]:
    """Score DASS-21 answers, persist analysis & prediction, and update user risk_status."""
    evaluation = score_dass21(raw_answers)

    user = db.session.get(User, user_id)
    if user is None:
        raise DassSessionNotFoundError("User not found.")

    session = _resolve_session_for_user(user_id, session_id_raw)
    analysis = DassAnalysis(
        session_id=session.id,
        depression_score=evaluation.depression.score,
        anxiety_score=evaluation.anxiety.score,
        stress_score=evaluation.stress.score,
        emotional_label=evaluation.emotional_label,
    )
    prediction = StressPrediction(
        user_id=user_id,
        predicted_stress_level=evaluation.predicted_stress_level,
        recommendation=evaluation.recommendation,
    )
    user.risk_status = evaluation.risk_status

    db.session.add(analysis)
    db.session.add(prediction)
    db.session.commit()
    return analysis, prediction, evaluation


def list_dass_history(user_id: uuid.UUID, limit: int = 20) -> list[DassAnalysis]:
    """Return DASS-21 evaluations for a student ordered newest first."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
        raise DassValidationError("limit must be between 1 and 100.")

    return (
        DassAnalysis.query.join(ChatSession, DassAnalysis.session_id == ChatSession.id)
        .filter(ChatSession.user_id == user_id)
        .order_by(DassAnalysis.created_at.desc(), DassAnalysis.id.desc())
        .limit(limit)
        .all()
    )


def get_latest_dass_analysis(user_id: uuid.UUID) -> DassAnalysis | None:
    """Return the most recent DASS-21 evaluation for a student, if any."""
    records = list_dass_history(user_id, limit=1)
    return records[0] if records else None
