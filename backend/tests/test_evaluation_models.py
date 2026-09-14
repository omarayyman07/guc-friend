"""
Pure tests for the evaluation framework's Pydantic models -- no
network, no production components.
"""

import pytest
from pydantic import ValidationError

from app.ai.evaluation.models import (
    EvaluationCase,
    EvaluationCategory,
    EvaluationResult,
    EvaluationSummary,
    ExternalFailure,
    LLMUsageSummary,
)


def test_case_requires_id_category_and_question():
    with pytest.raises(ValidationError):
        EvaluationCase(category="greeting")  # missing id and question


def test_case_accepts_minimal_fields():
    case = EvaluationCase(id="X-1", category="greeting", question="Hi")

    assert case.id == "X-1"
    assert case.category == EvaluationCategory.GREETING
    assert case.history == []
    assert case.requires_llm is False
    assert case.expected_intent is None


def test_case_rejects_unknown_category():
    with pytest.raises(ValidationError):
        EvaluationCase(id="X-2", category="not_a_real_category", question="Hi")


def test_case_accepts_full_verification_fields():
    case = EvaluationCase(
        id="VER-X",
        category="verification",
        question="What is the fee?",
        candidate_answer="The fee is 1400 LE.",
        evidence_documents=[{"document": "Regs", "page": 1, "text": "The fee is 1400 LE."}],
        expected_verification_action="PASS",
        expected_hallucination=False,
    )

    assert case.expected_verification_action == "PASS"
    assert case.evidence_documents[0]["document"] == "Regs"


def test_result_defaults_are_empty_not_none():
    result = EvaluationResult(case_id="X-1", category="greeting", passed=True)

    assert result.expected == {}
    assert result.actual == {}
    assert result.failures == []
    assert result.input_tokens is None  # "not measured", never a fabricated 0


def test_external_failure_requires_case_id_and_reason():
    failure = ExternalFailure(case_id="X-1", reason="Groq 429")

    assert failure.case_id == "X-1"
    assert "429" in failure.reason


def test_llm_usage_summary_defaults_to_tokens_unavailable():
    usage = LLMUsageSummary()

    assert usage.tokens_available is False
    assert usage.total_input_tokens is None


def test_summary_accepts_nested_results():
    summary = EvaluationSummary(
        dataset_version="1.0",
        timestamp="2026-01-01T00:00:00+00:00",
        mode="offline",
        total_cases=2,
        evaluated_cases=2,
        skipped_cases=0,
        passed=1,
        failed=1,
        pass_rate=0.5,
        failures=[EvaluationResult(case_id="X-1", category="greeting", passed=False, failures=["boom"])],
    )

    assert summary.failed == 1
    assert summary.failures[0].case_id == "X-1"
