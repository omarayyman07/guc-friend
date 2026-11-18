"""
Two deterministic helpers that make Whisper transcripts usable in a live
conversation (2026-11-18 voice overhaul):

- build_whisper_prompt(context): Whisper's `prompt` biases spelling and
  language toward the text it's given. A fixed vocabulary list helps
  with GUC terms in general; adding what was *just said* in the
  conversation (course codes, names, the last reply) is what fixes
  "the word we were just talking about came out wrong". Whisper only
  reads ~224 tokens of prompt, so it's bounded.

- clean_transcript(text, segments): Whisper "hears" words in noise and
  near-silence -- "Thank you.", "Thanks for watching!", "." are its
  well-known artefacts. In voice mode those became questions sent to
  the assistant. Drop low-confidence noise segments, then drop a
  transcript that is only an artefact. Real short replies ("yes",
  "no", "okay") are kept.
"""

import re

_VOCAB = (
    "GUC, German University in Cairo. Course codes like MATH 301, CSEN 202, "
    "CSEN 401, DMET 501, PHYS 101. Attendance, prerequisites, grading, "
    "remarking, midterm, tutorial, CMS."
)

MAX_PROMPT_CHARS = 800

_COURSE_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,5})\s?-?(\d{3})(?!\d)")

# Whisper artefacts on silence/noise (lower-cased, punctuation stripped).
_ARTEFACTS = {
    "thank you",
    "thank you very much",
    "thanks",
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "subscribe",
    "like and subscribe",
    "you",
    "bye",
    "bye bye",
    "uh",
    "um",
    "hmm",
    "so",
    "the end",
    "ترجمة نانسي قنقر",  # a frequent Arabic subtitle-credit hallucination
}
_MAX_ARTEFACT_WORDS = 4
_NO_SPEECH_PROB = 0.6
_LOW_AVG_LOGPROB = -1.0
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)


def build_whisper_prompt(context: str | None) -> str:
    """GUC vocabulary + course codes and text from the recent conversation, at most MAX_PROMPT_CHARS."""

    context = " ".join((context or "").split())
    if not context:
        return _VOCAB

    codes = []
    for letters, digits in _COURSE_CODE_RE.findall(context):
        code = f"{letters.upper()} {digits}"
        if code not in codes:
            codes.append(code)

    parts = [_VOCAB]
    if codes:
        parts.append("Courses mentioned: " + ", ".join(codes[:8]) + ".")

    head = " ".join(parts)
    room = MAX_PROMPT_CHARS - len(head) - 1
    if room > 40:
        # Whisper weighs the end of the prompt most, so keep the most
        # recent words when trimming.
        tail = context[-room:]
        if len(context) > room and " " in tail:
            tail = tail[tail.index(" ") + 1:]
        head = f"{head} {tail}"

    return head[:MAX_PROMPT_CHARS]


def _is_artefact(text: str) -> bool:
    plain = " ".join(_PUNCT_RE.sub(" ", text.lower()).split())
    if not plain:
        return True  # empty or punctuation only
    if len(plain.split()) > _MAX_ARTEFACT_WORDS:
        return False
    return plain in _ARTEFACTS


def clean_transcript(text: str, segments: list[dict] | None) -> str:
    """Drop low-confidence noise segments, then drop a transcript that is only a Whisper artefact."""

    text = (text or "").strip()

    if segments:
        kept = [
            segment for segment in segments
            if not (
                (segment.get("no_speech_prob") or 0) > _NO_SPEECH_PROB
                and (segment.get("avg_logprob") or 0) < _LOW_AVG_LOGPROB
            )
        ]
        if len(kept) != len(segments):
            text = " ".join((segment.get("text") or "").strip() for segment in kept).strip()

    if _is_artefact(text):
        return ""

    return text
