"""
Provider interfaces. The rest of the app talks to these, never to a
concrete provider -- so swapping Groq for something else (or for the
mock in tests) is a config change, not a code change.
"""

from abc import ABC, abstractmethod

from ..models import STTResult, TTSResult


class SpeechToTextProvider(ABC):

    name: str = "base"

    @abstractmethod
    def transcribe(
        self,
        audio: bytes,
        content_type: str,
        language: str | None = None,
        prompt: str | None = None,
    ) -> STTResult:
        """
        `audio` is the raw uploaded bytes; `content_type` is the browser-
        reported MIME type (e.g. "audio/webm"). `language` is an
        ISO-639-1 hint, or None to let the provider auto-detect.

        Must raise app.voice.models.VoiceError (with a user-safe message)
        on any failure -- never leak a provider/network exception.
        """


class TextToSpeechProvider(ABC):

    name: str = "base"

    @abstractmethod
    def synthesize(self, text: str, language: str = "auto") -> TTSResult:
        """
        `text` is already cleaned for speech (no markdown/citations).
        `language` is "auto" | "en" | "ar". Must raise VoiceError on
        failure.
        """


class DisabledProvider(SpeechToTextProvider, TextToSpeechProvider):
    """Stand-in when a capability is turned off -- every call is a clean, explained refusal."""

    name = "disabled"

    def __init__(self, what: str):
        self._what = what

    def transcribe(self, audio, content_type, language=None, prompt=None):
        from ..models import VoiceError

        raise VoiceError(f"{self._what} is not available.", status_code=503)

    def synthesize(self, text, language="auto"):
        from ..models import VoiceError

        raise VoiceError(f"{self._what} is not available.", status_code=503)
