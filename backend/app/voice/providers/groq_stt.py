"""
Groq Whisper speech-to-text. Reuses the app's existing Groq client
(app/llm/provider.py) -- no second API client, no new dependency.
`whisper-large-v3` handles English, Arabic, and code-switching, and
auto-detects language when none is given.
"""

from ..models import STTResult, VoiceError
from ..stt_quality import build_whisper_prompt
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

    def transcribe(
        self, audio: bytes, content_type: str, language: str | None = None, prompt: str | None = None
    ) -> STTResult:

        base = _base_type(content_type)
        ext = _CONTENT_TYPE_EXT.get(base, "webm")

        params = dict(
            model=self._model,
            file=(f"audio.{ext}", audio),
            response_format="verbose_json",
            # GUC vocabulary + the recent conversation (stt_quality.py).
            prompt=prompt or build_whisper_prompt(None),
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
            segments=_segments(response),
        )


def _segments(response) -> list[dict]:
    """verbose_json segments as plain dicts (the SDK returns dicts or objects depending on version)."""

    out = []
    for segment in getattr(response, "segments", None) or []:
        get = segment.get if isinstance(segment, dict) else (lambda key, s=segment: getattr(s, key, None))
        out.append({
            "text": get("text") or "",
            "no_speech_prob": _as_float(get("no_speech_prob")) or 0.0,
            "avg_logprob": _as_float(get("avg_logprob")) or 0.0,
        })
    return out


def _base_type(content_type: str) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def _as_float(value):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None
