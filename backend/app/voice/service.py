"""
The one interface the API layer talks to for voice. Owns validation,
normalization, TTS text-cleaning, the optional TTS cache, and turning
any provider failure into a safe VoiceError.

Never touches the orchestrator: transcribe() returns text for the
frontend to send through /ask itself; synthesize() speaks text that was
already generated.
"""

from .stt_quality import build_whisper_prompt, clean_transcript
from .factory import build_stt_provider, build_tts_provider
from .models import STTResult, TTSResult, VoiceError
from .normalization import normalize_transcript
from .providers.base import SpeechToTextProvider, TextToSpeechProvider
from .text_cleaning import clean_for_speech
from .. import config
from ..ai.cache import LRUCache, make_key
from ..observability.logging import get_logger

logger = get_logger("voice")


class VoiceService:

    def __init__(
        self,
        groq_client=None,
        stt_provider: SpeechToTextProvider | None = None,
        tts_provider: TextToSpeechProvider | None = None,
    ):
        # Explicit providers win (tests); otherwise build from config.
        self.stt = stt_provider or build_stt_provider(groq_client)
        self.tts = tts_provider or build_tts_provider(groq_client)
        self._tts_cache = LRUCache(max_entries=64)

    # -- STT --------------------------------------------------------------

    def transcribe(
        self,
        audio: bytes,
        content_type: str,
        language: str | None = None,
        log_extra: dict | None = None,
        context: str | None = None,
    ) -> dict:
        """
        Returns {"transcript", "normalized", "language", "duration_seconds"}.
        Raises VoiceError (safe message + status) on bad input or provider
        failure -- the caller maps it straight to an HTTP error.
        """

        log_extra = log_extra or {}

        if not audio:
            raise VoiceError("The recording was empty.", status_code=400)

        if len(audio) > config.STT_MAX_AUDIO_BYTES:
            raise VoiceError(
                f"That recording is too large (limit {config.STT_MAX_AUDIO_BYTES // (1024 * 1024)} MB).",
                status_code=413,
            )

        lang = (language or config.STT_LANGUAGE or "auto").lower()

        # `context` is recent conversation text (never logged): it goes into
        # Whisper's prompt so words just used are heard correctly.
        result: STTResult = self.stt.transcribe(
            audio, content_type, None if lang == "auto" else lang, prompt=build_whisper_prompt(context)
        )

        raw_chars = len((result.transcript or "").strip())
        # Drop Whisper's noise artefacts ("Thank you.", ".") -- an empty
        # transcript sends voice mode straight back to listening.
        transcript = clean_transcript(result.transcript, result.segments)
        normalized = normalize_transcript(transcript)

        logger.info(
            "stt_completed",
            extra={
                **log_extra,
                "provider": self.stt.name,
                "bytes": len(audio),
                "duration_seconds": result.duration_seconds,
                "language": result.language,
                "chars": len(transcript),
                "dropped_as_noise": raw_chars > 0 and not transcript,
                "normalized_changed": normalized != transcript,
            },
        )

        return {
            "transcript": transcript,
            "normalized": normalized,
            "language": result.language,
            "duration_seconds": result.duration_seconds,
        }

    # -- TTS --------------------------------------------------------------

    def synthesize(
        self,
        text: str,
        language: str = "auto",
        user_id: str | None = None,
        log_extra: dict | None = None,
    ) -> TTSResult:

        log_extra = log_extra or {}

        spoken = clean_for_speech(text or "")

        if not spoken:
            raise VoiceError("There was nothing to speak.", status_code=400)

        if len(spoken) > config.TTS_MAX_CHARS:
            raise VoiceError(
                f"That answer is too long to read aloud (limit {config.TTS_MAX_CHARS} characters).",
                status_code=400,
            )

        cache_key = None

        if config.TTS_CACHE_ENABLED:
            # Per-user key: never share synthesized audio between users
            # (a memory-personalized answer can contain personal facts).
            cache_key = make_key("tts", user_id or "anon", language, self.tts.name, spoken)
            cached = self._tts_cache.get(cache_key)
            if cached is not None:
                logger.info("tts_cache_hit", extra={**log_extra, "chars": len(spoken)})
                return cached

        result: TTSResult = self.tts.synthesize(spoken, language)

        if cache_key is not None:
            self._tts_cache.set(cache_key, result)

        logger.info(
            "tts_completed",
            extra={
                **log_extra,
                "provider": self.tts.name,
                "model": result.model,
                "voice": result.voice,
                "chars": len(spoken),
                "audio_bytes": len(result.audio),
            },
        )

        return result

    # -- capability report (for GET /voice/config) ----------------------

    def capabilities(self) -> dict:
        return {
            "stt_enabled": config.VOICE_ENABLED and config.STT_ENABLED and self.stt.name != "disabled",
            "tts_enabled": config.VOICE_ENABLED and config.TTS_ENABLED and self.tts.name != "disabled",
            "stt_language": config.STT_LANGUAGE,
            "max_audio_seconds": config.STT_MAX_AUDIO_SECONDS,
            "max_audio_bytes": config.STT_MAX_AUDIO_BYTES,
        }
