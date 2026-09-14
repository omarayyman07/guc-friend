"""
Classifies a message into one of the Intent categories so the
orchestrator can pick a pipeline without guessing.

Deterministic checks run first and are the only path for anything
unambiguous (greeting, calculation, obvious follow-up, etc.) -- this
keeps the common case free of any LLM call. Only genuinely ambiguous
messages fall through to a single light-model classification call, and
that call's result is cached so an identical (question, history) pair
never pays for it twice.
"""

import json
import re

from .cache import LRUCache, make_key
from .models import Intent, IntentResult
from .tools.calculator import (
    extract_expression,
    is_confident_calculation,
    normalize_percent_of,
)
from ..config import INTENT_CONFIDENCE_HIGH, INTENT_CONFIDENCE_LOW, LLM_MODEL_LIGHT
from ..observability.logging import get_logger

logger = get_logger("intent_classifier")

GREETING_PATTERNS = {
    "hi", "hello", "hey", "hiya", "yo", "sup",
    "thanks", "thank you", "thx", "ty",
    "ok", "okay", "cool", "great", "nice",
    "bye", "goodbye", "see you",
    "good morning", "good afternoon", "good evening",
}

CASUAL_PHRASES = (
    "how are you", "how's it going", "hows it going", "what's up", "whats up",
    "what can you do", "who are you", "what are you", "are you a bot",
    "are you human", "are you real", "tell me a joke", "good bot",
)

CLARIFICATION_PHRASES = (
    "what do you mean", "what does that mean", "can you clarify",
    "could you clarify", "i don't understand", "i dont understand",
    "can you explain that", "can you explain that again", "come again",
    "i'm confused", "im confused", "that doesn't make sense",
)

COMPARISON_MARKERS = (
    "compare ", " vs ", " vs. ", " versus ", "difference between",
    "which is better", "better than", "compared to",
)

PROCEDURAL_PREFIXES = (
    "how do i", "how can i", "how to", "what is the process",
    "what are the steps", "steps to", "procedure for", "process for",
    "what do i need to do",
)

FOLLOW_UP_PRONOUNS = {
    "it", "that", "this", "they", "those", "these", "them", "one",
}

_WORD_RE = re.compile(r"[a-zA-Z']+")
_CODE_FENCE_RE = re.compile(r"^```(?:json)?|```$", re.MULTILINE)

# Categories the light-model fallback is allowed to choose from.
# GREETING/CALCULATION are deliberately excluded -- deterministic
# checks already handle those reliably, so a model call is never the
# thing that decides "skip retrieval entirely."
_LLM_ALLOWED_INTENTS = {
    Intent.CASUAL_CONVERSATION.value,
    Intent.KNOWLEDGE_QUESTION.value,
    Intent.FOLLOW_UP.value,
    Intent.CLARIFICATION.value,
    Intent.COMPARISON.value,
    Intent.PROCEDURAL.value,
    Intent.UNKNOWN.value,
}

_CLASSIFICATION_PROMPT = """Classify the student's message into exactly one of these categories:

- CASUAL_CONVERSATION: small talk, not a real question (e.g. "how are you", "what can you do")
- KNOWLEDGE_QUESTION: a real question seeking university information
- FOLLOW_UP: refers back to something earlier in the conversation
- CLARIFICATION: asking the assistant to clarify or explain its previous answer
- COMPARISON: asking to compare two or more things
- PROCEDURAL: asking how to do something / what the steps or process are
- UNKNOWN: doesn't clearly fit any of the above

CONVERSATION (most recent last):
{history_text}

MESSAGE TO CLASSIFY:
{question}

Respond with ONLY a JSON object in exactly this shape, no other text:
{{"intent": "<ONE_OF_THE_CATEGORIES_ABOVE>", "confidence": <number between 0 and 1>, "reason": "<one short sentence>"}}
"""

_classification_cache = LRUCache()


def _matches_any(normalized: str, phrases) -> bool:
    return any(phrase in normalized for phrase in phrases)


def confidence_level(confidence: float) -> str:
    """
    HIGH/MEDIUM/LOW behavioral bucket for a classification confidence
    score. Not a claim of mathematical certainty -- just the threshold
    the orchestrator uses to decide whether a classification is trusted
    enough to take a shortcut pipeline, or should fall back to the
    safe, evidence-gathering default.
    """

    if confidence >= INTENT_CONFIDENCE_HIGH:
        return "HIGH"

    if confidence >= INTENT_CONFIDENCE_LOW:
        return "MEDIUM"

    return "LOW"


def _classify_with_llm(question: str, history: list[dict] | None, llm_client) -> IntentResult | None:

    if llm_client is None:
        return None

    history_text = "\n".join(
        f"{message.get('role', '?')}: {message.get('content', '')}"
        for message in (history or [])[-4:]
    ) or "(no prior conversation)"

    cache_key = make_key("intent_classify", question, history_text)
    cached = _classification_cache.get(cache_key)

    if cached is not None:
        return cached

    try:
        response = llm_client.chat.completions.create(
            model=LLM_MODEL_LIGHT,
            messages=[
                {
                    "role": "system",
                    "content": "You classify university-assistant chat messages. Respond with only valid JSON.",
                },
                {
                    "role": "user",
                    "content": _CLASSIFICATION_PROMPT.format(history_text=history_text, question=question),
                },
            ],
            temperature=0,
            max_tokens=150,
        )

        raw = _CODE_FENCE_RE.sub("", response.choices[0].message.content.strip()).strip()
        data = json.loads(raw)

        intent_value = str(data.get("intent", "")).upper().strip()

        if intent_value not in _LLM_ALLOWED_INTENTS:
            intent_value = Intent.UNKNOWN.value

        confidence = max(0.0, min(1.0, float(data.get("confidence", 0.5))))

        result = IntentResult(
            intent=Intent(intent_value),
            confidence=confidence,
            reason=str(data.get("reason") or "LLM classification."),
        )

        _classification_cache.set(cache_key, result)

        return result

    except Exception as error:
        logger.error("intent_classification_failed", extra={"error": str(error)})
        return None


def classify(question: str, history: list[dict] | None = None, llm_client=None) -> IntentResult:
    """
    Classify a message. Deterministic fast paths first (cheapest,
    covers the large majority of real traffic); falls through to a
    single cached light-model call only for genuinely ambiguous
    messages, and finally to a conservative KNOWLEDGE_QUESTION default
    if even that fails or isn't available.
    """

    normalized = question.strip().lower().rstrip("!.?,; ")
    has_history = bool(history)

    if normalized in GREETING_PATTERNS:
        return IntentResult(intent=Intent.GREETING, confidence=1.0, reason="Matched a known greeting phrase.")

    if _matches_any(normalized, CASUAL_PHRASES):
        return IntentResult(
            intent=Intent.CASUAL_CONVERSATION, confidence=0.9, reason="Matched a casual-conversation phrase."
        )

    if _matches_any(normalized, CLARIFICATION_PHRASES):
        return IntentResult(
            intent=Intent.CLARIFICATION, confidence=0.85, reason="Matched a clarification-request phrase."
        )

    if extract_expression(normalize_percent_of(question)) is not None:
        confidence = 0.95 if is_confident_calculation(question) else 0.6
        return IntentResult(
            intent=Intent.CALCULATION,
            confidence=confidence,
            reason="Contains a computable arithmetic expression.",
        )

    if _matches_any(normalized, COMPARISON_MARKERS):
        return IntentResult(
            intent=Intent.COMPARISON, confidence=0.8, reason="Contains comparison language (e.g. 'compare', 'vs')."
        )

    if normalized.startswith(PROCEDURAL_PREFIXES):
        return IntentResult(
            intent=Intent.PROCEDURAL, confidence=0.8, reason="Phrased as a how-to/procedural question."
        )

    words = _WORD_RE.findall(normalized)
    is_short = 0 < len(words) <= 6
    has_follow_up_pronoun = any(word in FOLLOW_UP_PRONOUNS for word in words)

    if has_history and is_short and has_follow_up_pronoun:
        return IntentResult(
            intent=Intent.FOLLOW_UP,
            confidence=0.75,
            reason="Short message with a pronoun referring to prior conversation.",
        )

    if has_history and is_short:
        # Genuinely ambiguous: a short message with conversation
        # history but no pronoun/pattern match could plausibly be a
        # follow-up, a clarification request, or just a short
        # standalone question (e.g. "what about grading?"). Worth one
        # light-model call. Deliberately narrow -- a longer message, or
        # any message with no history, is unambiguous enough to default
        # deterministically below without paying for a model call on
        # the common case.
        llm_result = _classify_with_llm(question, history, llm_client)

        if llm_result is not None:
            return llm_result

    return IntentResult(
        intent=Intent.KNOWLEDGE_QUESTION,
        confidence=0.7,
        reason="No deterministic pattern matched; defaulting to a knowledge question.",
    )
