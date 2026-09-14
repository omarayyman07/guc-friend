"""
Config-driven provider selection. Nothing else in the app constructs a
provider directly.
"""

from .providers.base import DisabledProvider, SpeechToTextProvider, TextToSpeechProvider
from .providers.mock import MockSTT, MockTTS
from .. import config


def build_stt_provider(groq_client=None) -> SpeechToTextProvider:

    if not (config.VOICE_ENABLED and config.STT_ENABLED):
        return DisabledProvider("Voice input")

    provider = config.STT_PROVIDER

    if provider == "mock":
        return MockSTT()

    if provider == "groq":
        from .providers.groq_stt import GroqWhisperSTT

        if groq_client is None:
            return DisabledProvider("Voice input")

        return GroqWhisperSTT(groq_client=groq_client, model=config.STT_MODEL)

    return DisabledProvider("Voice input")


def build_tts_provider(groq_client=None) -> TextToSpeechProvider:

    if not (config.VOICE_ENABLED and config.TTS_ENABLED):
        return DisabledProvider("Voice output")

    provider = config.TTS_PROVIDER

    if provider == "mock":
        return MockTTS()

    if provider == "groq":
        from .providers.groq_tts import GroqPlayAITTS

        if groq_client is None:
            return DisabledProvider("Voice output")

        return GroqPlayAITTS(
            groq_client=groq_client,
            model_en=config.TTS_MODEL,
            model_ar=config.TTS_MODEL_ARABIC,
            voice_en=config.TTS_VOICE,
            voice_ar=config.TTS_VOICE_ARABIC,
            response_format=config.TTS_FORMAT,
        )

    return DisabledProvider("Voice output")
