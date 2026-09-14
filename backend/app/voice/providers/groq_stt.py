"""
Groq Whisper speech-to-text. Reuses the app's existing Groq client
(app/llm/provider.py) -- no second API client, no new dependency.
`whisper-large-v3` handles English, Arabic, and code-switching, and
auto-detects language when none is given.
"""

from ..models import STTResult, VoiceError
from .base import SpeechToTextProvider
from ...observability.logging import get_logger

logger = get_logger("voice")

# Filename extension Groq needs to recognise the container. Whisper
# accepts flac/mp3/mp4/mpeg/mpga/m4a/ogg/wav/webm.
_CONTENT_TYPE_EXT = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/mpeg": "mp3",
    "audio/mpga": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/flac": "flac",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
}

# Seeded into Whisper's `prompt` to bias transcription toward the exact
# GUC identifiers a mis-hearing would corrupt (Section 5/6). Kept short
# -- a prompt is a hint, not training data.
_VOCAB_PROMPT = (
    "GUC, German University in Cairo. Course codes like MATH 301, CSEN 202, "
    "CSEN 401, DMET 501, PHYS 101. Attendance, prerequisites, grading, "
    "remarking, midterm, tutorial."
)

_SUPPORTED_CONTENT_TYPES = set(_CONTENT_TYPE_EXT)


class GroqWhisperSTT(SpeechToTextProvider):

    name = "groq"

    def __init__(self, groq_client, model: str, timeout: float = 60.0):
        self._client = groq_client
        self._model = model
        self._timeout = timeout

    @staticmethod
    def is_supported_content_type(content_type: str) -> bool:
        return _base_type(content_type) in _SUPPORTED_CONTENT_TYPES

    def transcribe(self, audio: bytes, content_type: str, language: str | None = None) -> STTResult:

        base = _base_type(content_type)
        ext = _CONTENT_TYPE_EXT.get(base, "webm")

        params = dict(
            model=self._model,
            file=(f"audio.{ext}", audio),
            response_format="verbose_json",
            prompt=_VOCAB_PROMPT,
            temperature=0,
            timeout=self._timeout,
        )

        if language and language.lower() not in ("auto", ""):
            params["language"] = language.lower()

        try:
            response = self._client.audio.transcriptions.create(**params)
        except Exception as error:  # noqa: BLE001 -- deliberately broad; detail is logged, not surfaced
            logger.error("stt_provider_error", extra={"provider": "groq", "error": repr(error)[:300]})
            raise VoiceError("Could not transcribe the audio. Please try again.", status_code=503) from error

        transcript = (getattr(response, "text", "") or "").strip()

        return STTResult(
            transcript=transcript,
            language=getattr(response, "language", None),
            duration_seconds=_as_float(getattr(response, "duration", None)),
        )


def _base_type(content_type: str) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def _as_float(value):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None
