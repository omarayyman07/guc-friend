"""
Pure unit tests for should_plan() -- no network. Covers the brief's own
worked examples (Section 1): simple/calculation/follow-up questions
must never trigger planning; a genuinely multi-entity conditional
question must.
"""

from app.ai.models import Intent, IntentResult
from app.ai.orchestrator import (
    PIPELINE_CALCULATION_FAST,
    PIPELINE_CASUAL,
    PIPELINE_COMPARISON,
    PIPELINE_GREETING,
    PIPELINE_KNOWLEDGE,
)
from app.ai.planning.decision import should_plan


def _intent(value, confidence=0.9):
    return IntentResult(intent=value, confidence=confidence, reason="x")


def test_simple_single_course_question_does_not_plan():
    used, _ = should_plan(
        "What is the MATH 301 attendance requirement?", _intent(Intent.KNOWLEDGE_QUESTION), PIPELINE_KNOWLEDGE
    )

    assert used is False


def test_calculation_fast_pipeline_never_plans():
    used, reason = should_plan("What is 15% of 240?", _intent(Intent.CALCULATION), PIPELINE_CALCULATION_FAST)

    assert used is False
    assert reason == "shortcut_pipeline"


def test_greeting_pipeline_never_plans():
    used, reason = should_plan("Hi", _intent(Intent.GREETING), PIPELINE_GREETING)

    assert used is False
    assert reason == "shortcut_pipeline"


def test_casual_pipeline_never_plans():
    used, reason = should_plan("how are you?", _intent(Intent.CASUAL_CONVERSATION), PIPELINE_CASUAL)

    assert used is False
    assert reason == "shortcut_pipeline"


def test_resolved_follow_up_with_no_second_entity_does_not_plan():
    """
    A Phase-9-resolved follow-up like "What about it? (referring to:
    MATH 301)" names only one course -- not enough entities to justify
    planning; the normal knowledge pipeline handles it.
    """

    used, reason = should_plan(
        "What about the grading? (referring to: MATH 301)", _intent(Intent.FOLLOW_UP), PIPELINE_KNOWLEDGE
    )

    assert used is False
    assert reason == "fewer_than_two_entities"


def test_plain_comparison_of_two_courses_does_not_plan():
    """A straightforward "compare A and B" has 2 entities but no conditional signal -- PIPELINE_COMPARISON already handles this adequately."""

    used, reason = should_plan(
        "Compare MATH 301 and CSEN 202.", _intent(Intent.COMPARISON), PIPELINE_COMPARISON
    )

    assert used is False
    assert reason == "no_multi_clause_signal"


def test_single_entity_graduation_conditional_question_triggers_planning():
    """The brief's own 'two-step' example (Section 25): one course code, but a genuine two-hop graduation conditional."""

    used, reason = should_plan(
        "Does failing CSEN 301 affect graduation?", _intent(Intent.KNOWLEDGE_QUESTION), PIPELINE_KNOWLEDGE
    )

    assert used is True
    assert reason == "single_entity_graduation_conditional_question"


def test_single_entity_without_graduation_topic_does_not_plan():
    """A single course with a conditional marker but no graduation/credit topic stays single-shot."""

    used, reason = should_plan(
        "Does failing CSEN 301 affect my transcript?", _intent(Intent.KNOWLEDGE_QUESTION), PIPELINE_KNOWLEDGE
    )

    assert used is False
    assert reason == "fewer_than_two_entities"


def test_multi_entity_conditional_question_triggers_planning():
    used, reason = should_plan(
        "Can I graduate if I failed CSEN 301, withdrew from MATH 301, and still need 6 credits?",
        _intent(Intent.KNOWLEDGE_QUESTION),
        PIPELINE_KNOWLEDGE,
    )

    assert used is True
    assert reason == "multi_entity_conditional_question"


def test_two_entities_with_conjunction_but_no_conditional_marker_does_not_plan():
    used, reason = should_plan(
        "Tell me about MATH 301 and CSEN 202.", _intent(Intent.KNOWLEDGE_QUESTION), PIPELINE_KNOWLEDGE
    )

    assert used is False
    assert reason == "no_multi_clause_signal"


def test_empty_question_does_not_plan():
    used, reason = should_plan("", _intent(Intent.UNKNOWN), PIPELINE_KNOWLEDGE)

    assert used is False
    assert reason == "empty_question"


def test_planner_disabled_short_circuits(monkeypatch):
    import app.ai.planning.decision as decision_module

    monkeypatch.setattr(decision_module, "PLANNER_ENABLED", False)

    used, reason = should_plan(
        "Can I graduate if I failed CSEN 301, withdrew from MATH 301, and still need 6 credits?",
        _intent(Intent.KNOWLEDGE_QUESTION),
        PIPELINE_KNOWLEDGE,
    )

    assert used is False
    assert reason == "planner_disabled"
