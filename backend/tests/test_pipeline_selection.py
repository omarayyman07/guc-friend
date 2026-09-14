"""
Pure unit tests for select_pipeline() -- no network, no database. This
is the piece that turns "confidence" into an actual behavioral rule: a
shortcut pipeline (skips retrieval/generation) is only reachable when
classification confidence is HIGH.
"""

from app.ai.models import Intent, IntentResult
from app.ai.orchestrator import (
    PIPELINE_CALCULATION_FAST,
    PIPELINE_CASUAL,
    PIPELINE_COMPARISON,
    PIPELINE_GREETING,
    PIPELINE_KNOWLEDGE,
    select_pipeline,
)


def test_high_confidence_greeting_takes_the_shortcut():
    result = IntentResult(intent=Intent.GREETING, confidence=0.95, reason="x")
    assert select_pipeline(result) == PIPELINE_GREETING


def test_low_confidence_greeting_falls_back_to_knowledge():
    """An uncertain classification must never skip evidence-gathering."""

    result = IntentResult(intent=Intent.GREETING, confidence=0.3, reason="x")
    assert select_pipeline(result) == PIPELINE_KNOWLEDGE


def test_high_confidence_casual_takes_the_shortcut():
    result = IntentResult(intent=Intent.CASUAL_CONVERSATION, confidence=0.9, reason="x")
    assert select_pipeline(result) == PIPELINE_CASUAL


def test_high_confidence_calculation_takes_the_fast_path():
    result = IntentResult(intent=Intent.CALCULATION, confidence=0.95, reason="x")
    assert select_pipeline(result) == PIPELINE_CALCULATION_FAST


def test_medium_confidence_calculation_falls_back_to_knowledge():
    """Regression guard for the "3+2 program" false positive: ambiguous calculation must not skip retrieval."""

    result = IntentResult(intent=Intent.CALCULATION, confidence=0.6, reason="x")
    assert select_pipeline(result) == PIPELINE_KNOWLEDGE


def test_comparison_always_retrieves_regardless_of_confidence():
    """Comparison is never a shortcut pipeline -- it always needs evidence for both sides."""

    high = IntentResult(intent=Intent.COMPARISON, confidence=0.95, reason="x")
    low = IntentResult(intent=Intent.COMPARISON, confidence=0.5, reason="x")

    assert select_pipeline(high) == PIPELINE_COMPARISON
    assert select_pipeline(low) == PIPELINE_COMPARISON


def test_knowledge_question_always_goes_to_knowledge_pipeline():
    result = IntentResult(intent=Intent.KNOWLEDGE_QUESTION, confidence=0.5, reason="x")
    assert select_pipeline(result) == PIPELINE_KNOWLEDGE


def test_unknown_intent_defaults_to_knowledge_pipeline():
    result = IntentResult(intent=Intent.UNKNOWN, confidence=0.9, reason="x")
    assert select_pipeline(result) == PIPELINE_KNOWLEDGE
