"""Typed inputs/outputs for the voice layer. Kept separate from the provider implementations."""

from pydantic import BaseModel, Field


class STTResult(BaseModel):
    """What a SpeechToTextProvider returns. `transcript` is the raw provider output."""

    transcript: str
    # ISO-639-1 code the provider detected/used, or None if unknown.
    language: str | None = None
    # Audio length in seconds, when the provider reports it (Whisper's
    # verbose_json does). None means "not reported" -- never fabricated.
    duration_seconds: float | None = None
    # Per-segment confidence from Whisper's verbose_json ({text,
    # no_speech_prob, avg_logprob}); empty when the provider has none.
    # Used to drop noise "words" (see stt_quality.clean_transcript).
    segments: list[dict] = Field(default_factory=list)


class TTSResult(BaseModel):
    """What a TextToSpeechProvider returns."""

    audio: bytes
    media_type: str = "audio/wav"
    # The model/voice actually used, for observability (never the API key).
    model: str | None = None
    voice: str | None = None

    model_config = {"arbitrary_types_allowed": True}


class TTSRequest(BaseModel):
    """POST /voice/tts body."""

    text: str = Field(min_length=1)
    # "auto" (detect from the text), or an explicit "en" / "ar".
    language: str = "auto"


class VoiceSessionTelemetry(BaseModel):
    """
    POST /voice/telemetry body -- a per-session summary the frontend
    sends when interactive voice mode ends. Numbers and counts only:
    NO audio, NO transcript text. All fields bounded so a bad client
    can't write junk.
    """

    turns: int = Field(ge=0, le=1000)
    interruptions: int = Field(ge=0, le=1000)
    stt_ms_p50: float | None = Field(default=None, ge=0, le=600000)
    ttfa_ms_p50: float | None = Field(default=None, ge=0, le=600000)
    turn_ms_p50: float | None = Field(default=None, ge=0, le=3600000)
    session_ms: float = Field(ge=0, le=24 * 3600000)


class VoiceError(Exception):
    """
    A voice operation failed. `message` is safe to show a user; the
    underlying provider/network detail is only ever logged, never
    surfaced (Section 18).
    """

    def __init__(self, message: str, *, status_code: int = 503):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
