"""
Deterministic fake providers -- no network, no quota. Used by every
deterministic test and available as a real local-dev option
(STT_PROVIDER=mock / TTS_PROVIDER=mock) so the whole voice stack can be
exercised without a Groq key.
"""

import struct

from .base import SpeechToTextProvider, TextToSpeechProvider
from ..models import STTResult, TTSResult, VoiceError

# A test drives MockSTT by prepending this marker + the desired
# transcript as UTF-8 to the "audio" bytes. Anything else yields the
# default sentence. This keeps the provider a pure function of its
# input (no shared mutable state between tests).
_TRANSCRIPT_MARKER = b"MOCK_STT_TRANSCRIPT:"
_DEFAULT_TRANSCRIPT = "What are the MATH 301 attendance requirements?"


class MockSTT(SpeechToTextProvider):

    name = "mock"

    def transcribe(self, audio: bytes, content_type: str, language: str | None = None, prompt: str | None = None) -> STTResult:

        if not audio:
            raise VoiceError("The recording was empty.", status_code=400)

        if audio.startswith(_TRANSCRIPT_MARKER):
            transcript = audio[len(_TRANSCRIPT_MARKER):].decode("utf-8", errors="replace")
        else:
            transcript = _DEFAULT_TRANSCRIPT

        return STTResult(
            transcript=transcript,
            language=language if language and language != "auto" else "en",
            # A stable, obviously-fake duration derived from size.
            duration_seconds=round(len(audio) / 16000, 2),
        )


class MockTTS(TextToSpeechProvider):

    name = "mock"

    def synthesize(self, text: str, language: str = "auto") -> TTSResult:

        if not text.strip():
            raise VoiceError("There was nothing to speak.", status_code=400)

        # A minimal but structurally valid 44-byte WAV header followed by
        # `len(text)` silent sample bytes -- deterministic and inspectable
        # in a test without pulling in an audio library.
        payload = b"\x00" * len(text)
        header = _wav_header(len(payload))

        return TTSResult(audio=header + payload, media_type="audio/wav", model="mock", voice="mock")


def _wav_header(data_len: int) -> bytes:
    sample_rate = 16000
    return (
        b"RIFF"
        + struct.pack("<I", 36 + data_len)
        + b"WAVE"
        + b"fmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate, 1, 8)
        + b"data"
        + struct.pack("<I", data_len)
    )
