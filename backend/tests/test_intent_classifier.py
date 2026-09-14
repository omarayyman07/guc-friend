"""
Intent classification tests. The deterministic paths (the large
majority of real traffic) need no LLM and are tested with
llm_client=None. The one genuinely ambiguous path (a short message with
history and no clear pattern) is tested against the real Groq client,
per project rule -- no mocking of the LLM.
"""

import pytest

from app.ai.intent_classifier import classify, confidence_level
from app.ai.models import Intent
from app.llm.provider import LLMProvider


def test_greeting_is_deterministic_and_high_confidence():
    result = classify("hi", history=[])

    assert result.intent == Intent.GREETING
    assert confidence_level(result.confidence) == "HIGH"


def test_greeting_with_punctuation():
    result = classify("Thanks!", history=[{"role": "user", "content": "..."}])

    assert result.intent == Intent.GREETING


def test_casual_conversation():
    result = classify("how are you", history=[])

    assert result.intent == Intent.CASUAL_CONVERSATION


def test_clarification():
    result = classify("what do you mean?", history=[{"role": "assistant", "content": "..."}])

    assert result.intent == Intent.CLARIFICATION


def test_comparison():
    result = classify("Compare Math 301 and Math 302", history=[])

    assert result.intent == Intent.COMPARISON


def test_procedural():
    result = classify("How do I register for a course?", history=[])

    assert result.intent == Intent.PROCEDURAL


def test_calculation_high_confidence_when_question_is_essentially_the_expression():
    result = classify("What is 15% of 240?", history=[])

    assert result.intent == Intent.CALCULATION
    assert confidence_level(result.confidence) == "HIGH"


def test_calculation_lower_confidence_when_embedded_in_a_longer_question():
    """
    Regression guard: "3+2" inside a longer, clearly non-mathematical
    question (a GUC dual-degree program name) must not be treated as a
    confident calculation -- this was a real false positive found and
    fixed in an earlier pass.
    """

    result = classify("Is the CSEN 3+2 program still offered?", history=[])

    assert result.intent == Intent.CALCULATION
    assert confidence_level(result.confidence) != "HIGH"


def test_hyphenated_course_code_is_not_classified_as_calculation():
    """
    Regression guard: a hyphenated GUC identifier ("CSEN-202") used to
    be classified as CALCULATION (its "-202" tail misread as unary
    minus), which then injected a nonsensical calculator result into
    real retrieval evidence. General fix at the calculator's
    extract_expression() layer -- not specific to CSEN or to this exact
    question wording.
    """

    for question in ["CSEN-202", "CSEN-202 course", "MATH-301", "What is MATH-301 about?"]:
        result = classify(question, history=[])
        assert result.intent != Intent.CALCULATION, f"{question!r} was wrongly classified as CALCULATION"


def test_genuine_subtraction_is_still_classified_as_calculation():
    result = classify("202 - 3", history=[])

    assert result.intent == Intent.CALCULATION
    assert confidence_level(result.confidence) == "HIGH"


def test_follow_up_with_pronoun_and_history():
    result = classify("How much does it cost?", history=[{"role": "user", "content": "Tell me about Math 301"}])

    assert result.intent == Intent.FOLLOW_UP


def test_short_pronoun_message_without_history_is_not_a_follow_up():
    result = classify("What about it?", history=[])

    assert result.intent != Intent.FOLLOW_UP


def test_long_question_defaults_to_knowledge_question_without_llm_call():
    """No history, no deterministic pattern, and it's a real question -- must resolve without any LLM call (llm_client=None)."""

    result = classify(
        "What are the prerequisites for taking the Math 301 course next semester?",
        history=[],
        llm_client=None,
    )

    assert result.intent == Intent.KNOWLEDGE_QUESTION


def test_plain_first_question_needs_no_llm_call():
    """The common case -- a normal opening question -- must stay free even without llm_client."""

    result = classify("What are we taking in Math 301?", history=[], llm_client=None)

    assert result.intent == Intent.KNOWLEDGE_QUESTION


def test_confidence_level_thresholds():
    assert confidence_level(0.95) == "HIGH"
    assert confidence_level(0.75) == "HIGH"
    assert confidence_level(0.5) == "MEDIUM"
    assert confidence_level(0.4) == "MEDIUM"
    assert confidence_level(0.1) == "LOW"


@pytest.fixture(scope="module")
def llm_client():
    return LLMProvider().client


def test_ambiguous_short_followup_uses_real_llm_fallback(llm_client):
    """
    A short message with history but no matched pronoun/pattern is the
    one genuinely ambiguous case that should fall through to the light
    model. Hits the real Groq API, per project rule.
    """

    history = [
        {"role": "user", "content": "What is Math 301?"},
        {"role": "assistant", "content": "Math 301 is a calculus and differential equations course."},
    ]

    result = classify("what about grading?", history=history, llm_client=llm_client)

    assert result.intent in {
        Intent.FOLLOW_UP,
        Intent.CLARIFICATION,
        Intent.KNOWLEDGE_QUESTION,
    }
    assert 0.0 <= result.confidence <= 1.0
    assert result.reason
