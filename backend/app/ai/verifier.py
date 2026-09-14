import re

# Lightweight heuristic verification -- deliberately NOT a second LLM
# call. The system prompt already enforces grounding and refuses to
# answer when the documents don't support it (verified correct in
# extensive live testing). This adds a cheap structural signal on top
# of that, not a redundant re-generation pass.

SUPPORTED = "SUPPORTED"
PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
UNSUPPORTED = "UNSUPPORTED"

_REFUSAL_MARKERS = (
    "couldn't find enough information",
    "couldn't find enough info",
    "couldn't search the guc",
    "couldn't generate an answer",
)

_WORD_RE = re.compile(r"[a-zA-Z]{4,}")

_SUPPORTED_THRESHOLD = 0.55
_PARTIAL_THRESHOLD = 0.3


def _content_words(text: str) -> set[str]:
    return {
        word.lower()
        for word in _WORD_RE.findall(text)
    }


def verify(answer: str, context: str) -> dict:
    """
    Classifies an answer's grounding as SUPPORTED / PARTIALLY_SUPPORTED
    / UNSUPPORTED by how much of its substantive vocabulary actually
    appears in the retrieved context.
    """

    lowered = answer.lower()

    if any(marker in lowered for marker in _REFUSAL_MARKERS):
        return {
            "status": UNSUPPORTED,
            "overlap": 0.0,
        }

    answer_words = _content_words(answer)

    if not answer_words:
        return {
            "status": SUPPORTED,
            "overlap": 1.0,
        }

    context_words = _content_words(context)
    overlap_words = answer_words & context_words
    overlap = len(overlap_words) / len(answer_words)

    if overlap >= _SUPPORTED_THRESHOLD:
        status = SUPPORTED
    elif overlap >= _PARTIAL_THRESHOLD:
        status = PARTIALLY_SUPPORTED
    else:
        status = UNSUPPORTED

    return {
        "status": status,
        "overlap": round(overlap, 3),
    }
