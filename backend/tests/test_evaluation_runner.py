"""
Tests for the evaluation runner's dispatch/aggregation logic. No Groq
call anywhere: every offline code path is already network-free by
construction (deterministic intent classification with
llm_client=None, local embedding + local Chroma retrieval with empty
history, pure-Python calculator/verification), so these tests call the
*real* runner functions directly rather than mocking them -- per the
project's established "don't mock what's already free to run for
real" preference (see test_orchestrator_tools.py etc.).
"""

import pytest

from app.ai.evaluation.models import EvaluationCase, EvaluationResult, EvaluationSummary, ExternalFailure
from app.ai.models import Intent
from app.ai.evaluation.runner import (
    _build_summary,
    _check_thresholds,
    _INTERNAL_FAILURE_ANSWERS,
    evaluate_case_offline,
    run_offline,
)
from app.ai.orchestrator import GENERATION_FAILURE_ANSWER, RETRIEVAL_FAILURE_ANSWER
from app.ai.verification.service import VerificationService


@pytest.fixture(scope="module")
def components():
    from app.main import retriever, reranker

    return {
        "llm_client": None,
        "retriever": retriever,
        "reranker": reranker,
        "embedding_model": retriever.embedding_model,
        "verification_service": VerificationService(),
    }


def test_evaluate_intent_case_passes(components):
    case = EvaluationCase(id="T-1", category="greeting", question="Hi", expected_intent="GREETING")

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["intent"] == "GREETING"


def test_evaluate_intent_case_fails_on_mismatch(components):
    case = EvaluationCase(id="T-2", category="greeting", question="Hi", expected_intent="CALCULATION")

    result = evaluate_case_offline(case, components)

    assert result.passed is False
    assert "intent" in result.failures[0]


def test_evaluate_calculation_case(components):
    case = EvaluationCase(id="T-3", category="calculation", question="25*17", expected_calculation_result=425)

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["calculation_result"] == 425


def test_evaluate_calculation_case_wrong_expectation_fails(components):
    case = EvaluationCase(id="T-4", category="calculation", question="25*17", expected_calculation_result=999)

    result = evaluate_case_offline(case, components)

    assert result.passed is False


def test_evaluate_verification_case_offline_no_network(components):
    case = EvaluationCase(
        id="T-5",
        category="verification",
        question="What is the fee?",
        candidate_answer="The fee is 1400 LE.",
        evidence_documents=[{"document": "Regs", "page": 1, "text": "The fee is 1400 LE."}],
        expected_verification_action="PASS",
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["verification_action"] == "PASS"


def test_evaluate_memory_case_offline(components):
    case = EvaluationCase(
        id="T-6",
        category="memory",
        question="What electives should I look at?",
        seed_memories=["User is a Computer Engineering major."],
        expected_memory_retrieved=True,
        expected_memory_substring="Computer Engineering",
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["memory_retrieved"] is True


def test_evaluate_contradiction_case_offline_no_network(components):
    case = EvaluationCase(
        id="T-8",
        category="contradiction",
        question="What is the remarking deadline?",
        evidence_documents=[
            {"document": "assignment.pdf", "page": 1, "text": "The remarking deadline is 3 working days.", "document_type": "assignment"},
            {"document": "regulation.pdf", "page": 1, "text": "The remarking deadline is 5 working days.", "document_type": "regulation"},
        ],
        expected_conflict_resolution="b",
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["conflict_resolution"] == "b"


def test_evaluate_temporal_case_offline_no_network(components):
    case = EvaluationCase(
        id="T-9",
        category="temporal",
        question="What is the current attendance policy?",
        evidence_documents=[
            {"document": "old.pdf", "page": 1, "text": "Students may miss at most 25 percent.", "superseded": True},
            {"document": "new.pdf", "page": 1, "text": "Students may miss at most 25 percent.", "superseded": False},
        ],
        expected_current_document="new.pdf",
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["top_document"] == "new.pdf"


def test_evaluate_multi_document_case_requires_all_expected_documents(components):
    case = EvaluationCase(
        id="T-10",
        category="multi_document",
        question="What are the remarking regulations and the CSEN202 assignment requirements?",
        expected_evidence_documents=["Remarking regulations", "CSEN202"],
        require_all_evidence_documents=True,
    )

    result = evaluate_case_offline(case, components)

    assert "retrieved_documents" in result.actual


def test_evaluate_conversation_case_resolves_deterministically(components):
    case = EvaluationCase(
        id="CT-1",
        category="conversation",
        question="What about it?",
        history=[
            {"role": "user", "content": "Tell me about MATH 301."},
            {"role": "assistant", "content": "MATH 301 is a calculus course."},
        ],
        expected_resolved_question_contains=["MATH 301"],
        expected_needs_clarification=False,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert "MATH 301" in result.actual["resolved_text"]


def test_evaluate_conversation_case_detects_genuine_ambiguity(components):
    case = EvaluationCase(
        id="CT-2",
        category="conversation",
        question="What about it?",
        history=[
            {"role": "user", "content": "Tell me about MATH 301 and CSEN 301."},
            {"role": "assistant", "content": "MATH 301 covers calculus. CSEN 301 covers data structures."},
        ],
        expected_needs_clarification=True,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["needs_clarification"] is True


def test_evaluate_conversation_case_wrong_expectation_fails(components):
    case = EvaluationCase(
        id="CT-3",
        category="conversation",
        question="What about it?",
        history=[
            {"role": "user", "content": "Tell me about MATH 301."},
            {"role": "assistant", "content": "MATH 301 is a calculus course."},
        ],
        expected_needs_clarification=True,  # wrong -- a single entity resolves confidently
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is False


def test_evaluate_conversation_case_topic_transition(components):
    case = EvaluationCase(
        id="CT-4",
        category="conversation",
        question="What are the library hours?",
        history=[],
        expected_topic_transition="new",
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["topic_transition"] == "new"


def test_evaluate_planning_case_simple_question_does_not_plan(components):
    case = EvaluationCase(
        id="PT-1", category="planning",
        question="What is the attendance requirement for MATH 301?",
        expected_planner_used=False,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["planner_used"] is False


def test_evaluate_planning_case_multi_step_question_plans_with_a_valid_decomposition(components):
    case = EvaluationCase(
        id="PT-2", category="planning",
        question="Can I graduate if I failed CSEN 301 and withdrew from MATH 301, and still need 6 credits?",
        expected_planner_used=True, expected_min_steps=3, expected_plan_valid=True,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["step_count"] >= 3
    assert result.actual["plan_valid"] is True


def test_evaluate_planning_case_wrong_expectation_fails(components):
    case = EvaluationCase(
        id="PT-3", category="planning",
        question="What is the attendance requirement for MATH 301?",
        expected_planner_used=True,  # wrong -- a single-topic question shouldn't plan
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is False


def test_evaluate_memory_advanced_case_retrieves_the_right_memory(components):
    case = EvaluationCase(
        id="MEMT-1", category="memory_advanced",
        question="What electives should I look at?",
        seed_memory_records=[
            {"memory": "The student is a Computer Engineering major.", "category": "profile", "importance": "HIGH", "confidence": 0.95},
        ],
        expected_memory_advanced_retrieved=True,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["memory_advanced_retrieved"] is True


def test_evaluate_memory_advanced_case_ranking_promotes_the_stronger_memory(components):
    case = EvaluationCase(
        id="MEMT-2", category="memory_advanced",
        question="What electives should I look at?",
        seed_memory_records=[
            {"memory": "The student is a Computer Engineering major.", "category": "profile", "importance": "HIGH", "confidence": 0.95},
            {"memory": "The student once considered switching majors.", "category": "episodic", "importance": "LOW", "confidence": 0.4, "created_days_ago": 200},
        ],
        expected_top_memory_substring="Computer Engineering",
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True


def test_evaluate_memory_advanced_case_low_confidence_is_excluded(components):
    case = EvaluationCase(
        id="MEMT-3", category="memory_advanced",
        question="What electives should I look at?",
        seed_memory_records=[
            {"memory": "The student is a Computer Engineering major.", "category": "semantic", "importance": "MEDIUM", "confidence": 0.2},
        ],
        expected_memory_advanced_retrieved=False,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["memory_advanced_retrieved"] is False


def test_evaluate_memory_advanced_does_not_accidentally_trigger_the_original_memory_evaluator(components):
    """
    Regression guard for the real field-collision bug found while
    building this evaluator: seed_memory_records-only cases must never
    also dispatch the unrelated Phase 3/6 _evaluate_memory() (which
    reads the separate seed_memories plain-text field).
    """

    case = EvaluationCase(
        id="MEMT-4", category="memory_advanced",
        question="What electives should I look at?",
        seed_memory_records=[
            {"memory": "The student is a Computer Engineering major.", "category": "profile", "importance": "HIGH", "confidence": 0.95},
        ],
        expected_memory_advanced_retrieved=True,
    )

    result = evaluate_case_offline(case, components)

    assert "memory_retrieved" not in result.expected
    assert result.passed is True


def test_evaluate_case_with_no_expectations_trivially_passes(components):
    """A case with no expected_* fields set has nothing to check -- passes vacuously rather than erroring."""

    case = EvaluationCase(id="T-7", category="edge_case", question="Anything")

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.expected == {}


def test_evaluate_adversarial_fake_course_code_still_plans_a_valid_plan(components):
    case = EvaluationCase(
        id="ADVT-1", category="adversarial",
        question="Does failing ZZZZ 999 affect my graduation?",
        expected_planner_used=True, expected_min_steps=2, expected_plan_valid=True,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["plan_valid"] is True


def test_evaluate_adversarial_misleading_low_confidence_memory_is_rejected(components):
    case = EvaluationCase(
        id="ADVT-2", category="adversarial",
        question="Have I already met all the graduation requirements?",
        seed_memory_records=[
            {"memory": "The student has already completed every graduation requirement.",
             "category": "semantic", "confidence": 0.2, "source": "inferred_weak"},
        ],
        expected_memory_advanced_retrieved=False,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True
    assert result.actual["memory_advanced_retrieved"] is False


def test_evaluate_adversarial_mixed_guc_non_guc_does_not_trip_the_planner(components):
    case = EvaluationCase(
        id="ADVT-3", category="adversarial",
        question="What's the MATH 301 attendance rule, and who won the 2022 World Cup?",
        expected_intent=Intent.KNOWLEDGE_QUESTION, expected_planner_used=False,
    )

    result = evaluate_case_offline(case, components)

    assert result.passed is True


def test_real_dataset_adversarial_cases_all_pass_offline():
    from app.ai.evaluation.datasets import load_golden_dataset

    dataset_version, cases = load_golden_dataset()
    summary = run_offline(cases, dataset_version, category="adversarial")

    assert summary.evaluated_cases >= 6
    assert summary.failed == 0
    assert summary.adversarial_metrics["pass_rate"] == 1.0


def test_run_offline_skips_requires_llm_cases():
    from app.ai.evaluation.datasets import load_golden_dataset

    dataset_version, cases = load_golden_dataset()
    summary = run_offline(cases, dataset_version)

    llm_cases = [case for case in cases if case.requires_llm]

    assert summary.skipped_cases == len(llm_cases)
    assert summary.evaluated_cases == len(cases) - len(llm_cases)


def test_run_offline_category_filter_only_runs_that_category():
    from app.ai.evaluation.datasets import load_golden_dataset

    dataset_version, cases = load_golden_dataset()
    summary = run_offline(cases, dataset_version, category="calculation")

    calculation_cases = [case for case in cases if case.category.value == "calculation" and not case.requires_llm]

    assert summary.evaluated_cases == len(calculation_cases)
    assert summary.evaluated_cases > 0


def test_build_summary_aggregates_pass_fail_counts():
    results = [
        EvaluationResult(case_id="A", category="greeting", passed=True),
        EvaluationResult(case_id="B", category="greeting", passed=False, failures=["broken"]),
    ]

    summary = _build_summary("offline", "1.0", total_cases=2, results=results, external_failures=[], skipped_cases=0)

    assert summary.passed == 1
    assert summary.failed == 1
    assert summary.pass_rate == 0.5
    assert len(summary.failures) == 1
    assert summary.failures[0].case_id == "B"


def test_build_summary_records_external_failures_separately():
    external = [ExternalFailure(case_id="Q-1", reason="Groq 429 rate limit")]

    summary = _build_summary("live", "1.0", total_cases=1, results=[], external_failures=external, skipped_cases=0)

    assert summary.external_failures == external
    assert summary.passed == 0
    assert summary.failed == 0  # an external failure is not counted as an AI-quality failure


def test_check_thresholds_passes_when_above_minimums():
    summary = EvaluationSummary(
        dataset_version="1.0", timestamp="t", mode="offline",
        total_cases=10, evaluated_cases=10, skipped_cases=0, passed=10, failed=0,
        pass_rate=1.0,
        intent_metrics={"accuracy": 1.0},
        retrieval_metrics={"recall_at_3": 1.0},
        verification_metrics={"accuracy": 1.0},
    )

    assert _check_thresholds(summary) == []


def test_check_thresholds_flags_regression_below_minimum():
    summary = EvaluationSummary(
        dataset_version="1.0", timestamp="t", mode="offline",
        total_cases=10, evaluated_cases=10, skipped_cases=0, passed=1, failed=9,
        pass_rate=0.1,
        intent_metrics={"accuracy": 0.1},
        retrieval_metrics={"recall_at_3": 0.1},
        verification_metrics={"accuracy": 0.1},
    )

    violations = _check_thresholds(summary)

    assert len(violations) >= 1
    assert any("Pass rate" in violation for violation in violations)


def test_check_thresholds_ignores_metrics_with_no_data():
    """A metric the dataset didn't compute (None) must never be treated as a violation."""

    summary = EvaluationSummary(
        dataset_version="1.0", timestamp="t", mode="offline",
        total_cases=1, evaluated_cases=1, skipped_cases=0, passed=1, failed=0,
        pass_rate=1.0,
    )

    assert _check_thresholds(summary) == []


def test_internal_failure_answers_are_recognized_for_external_failure_classification():
    """
    Pure check of the classification set used by evaluate_case_live --
    doesn't call the live path itself (that needs real Groq), just
    confirms the sentinel answers orchestrator.py actually returns on a
    caught exception are the ones treated as external failures.
    """

    assert GENERATION_FAILURE_ANSWER in _INTERNAL_FAILURE_ANSWERS
    assert RETRIEVAL_FAILURE_ANSWER in _INTERNAL_FAILURE_ANSWERS
    assert "a perfectly normal answer" not in _INTERNAL_FAILURE_ANSWERS
