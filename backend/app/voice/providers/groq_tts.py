"""
Groq text-to-speech (Canopy Labs Orpheus). Same shared Groq client as
STT/LLM.

Orpheus has separate English and Arabic models -- there is no single
mixed-language model. We route per-answer by dominant script: a
mostly-Arabic answer uses the Arabic model/voice, otherwise English. A
mixed answer will mispronounce the minority-language fragments --
documented as a known limitation, not worked around with translation.

Note: these models require a one-time terms acceptance by the Groq org
admin in the console. Until then the API returns an error, which
surfaces here as a VoiceError and the frontend keeps showing the text
answer normally. The model/voice names are config-driven -- if Groq's
catalogue changes again, set TTS_MODEL / TTS_VOICE etc. rather than
editing this file.
"""

import re

from ..models import TTSResult, VoiceError
from .base import TextToSpeechProvider
from ...observability.logging import get_logger

logger = get_logger("voice")

_ARABIC_CHAR_RE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")


def dominant_language(text: str) -> str:
    """"ar" if Arabic letters clearly outweigh Latin ones, else "en". Deterministic, no model call."""

    arabic = len(_ARABIC_CHAR_RE.findall(text))
    latin = len(_LATIN_CHAR_RE.findall(text))

    if arabic and arabic >= latin:
        return "ar"

    return "en"


class GroqPlayAITTS(TextToSpeechProvider):

    name = "groq"

    def __init__(
        self,
        groq_client,
        model_en: str,
        model_ar: str,
        voice_en: str,
        voice_ar: str,
        response_format: str = "wav",
        timeout: float = 30.0,
    ):
        self._client = groq_client
        self._model_en = model_en
        self._model_ar = model_ar
        self._voice_en = voice_en
        self._voice_ar = voice_ar
        self._format = response_format
        self._timeout = timeout

    def synthesize(self, text: str, language: str = "auto") -> TTSResult:

        if not text.strip():
            raise VoiceError("There was nothing to speak.", status_code=400)

        lang = language.lower() if language and language.lower() in ("en", "ar") else dominant_language(text)

        if lang == "ar":
            model, voice = self._model_ar, self._voice_ar
        else:
            model, voice = self._model_en, self._voice_en

        try:
            response = self._client.audio.speech.create(
                model=model,
                voice=voice,
                input=text,
                response_format=self._format,
                timeout=self._timeout,
            )
            audio = response.read()
        except Exception as error:  # noqa: BLE001
            logger.error(
                "tts_provider_error",
                extra={"provider": "groq", "model": model, "error": repr(error)[:300]},
            )
            raise VoiceError("Could not generate audio for this answer.", status_code=503) from error

        media_type = "audio/wav" if self._format == "wav" else f"audio/{self._format}"

        return TTSResult(audio=audio, media_type=media_type, model=model, voice=voice)
