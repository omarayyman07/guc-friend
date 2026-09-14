"""
Tests for loading/validating the golden dataset -- no network. Uses
temp JSON files for the malformed-input cases so the real
golden_dataset.json is never touched.
"""

import json

import pytest

from app.ai.evaluation.datasets import DatasetError, load_golden_dataset
from app.ai.evaluation.models import EvaluationCategory


def test_real_golden_dataset_loads():
    version, cases = load_golden_dataset()

    assert version
    # Phase 6's original 30-50 target; Phases 8-12 expanded this with
    # real hybrid-retrieval/contradiction/temporal/conversation/planning/
    # memory-advanced/adversarial categories, still small and meaningful,
    # not unbounded.
    assert 30 <= len(cases) <= 110, "dataset should be small but meaningful"


def test_real_golden_dataset_has_no_duplicate_ids():
    _, cases = load_golden_dataset()

    ids = [case.id for case in cases]

    assert len(ids) == len(set(ids))


def test_real_golden_dataset_covers_required_categories():
    _, cases = load_golden_dataset()

    categories = {case.category for case in cases}

    required = {
        EvaluationCategory.GREETING,
        EvaluationCategory.KNOWLEDGE,
        EvaluationCategory.CALCULATION,
        EvaluationCategory.FOLLOW_UP,
        EvaluationCategory.COMPARISON,
        EvaluationCategory.RETRIEVAL,
        EvaluationCategory.MEMORY,
        EvaluationCategory.TOOL_SELECTION,
        EvaluationCategory.VERIFICATION,
        EvaluationCategory.HALLUCINATION,
        EvaluationCategory.REGRESSION,
    }

    assert required <= categories


def test_real_golden_dataset_covers_phase8_knowledge_engine_categories():
    _, cases = load_golden_dataset()

    categories = {case.category for case in cases}

    required = {
        EvaluationCategory.EXACT_MATCH,
        EvaluationCategory.LEXICAL,
        EvaluationCategory.METADATA_FILTER,
        EvaluationCategory.HYBRID,
        EvaluationCategory.MULTI_DOCUMENT,
        EvaluationCategory.TEMPORAL,
        EvaluationCategory.CONTRADICTION,
        EvaluationCategory.CROSS_DOMAIN,
    }

    assert required <= categories


def test_real_golden_dataset_covers_phase9_conversation_category():
    _, cases = load_golden_dataset()

    conversation_cases = [case for case in cases if case.category == EvaluationCategory.CONVERSATION]

    assert conversation_cases
    # At least one case of each kind the benchmark actually measures.
    assert any(case.expected_needs_clarification is True for case in conversation_cases)
    assert any(case.expected_needs_clarification is False for case in conversation_cases)
    assert any(case.expected_resolved_question_contains for case in conversation_cases)
    assert any(case.expected_topic_transition is not None for case in conversation_cases)


def test_real_golden_dataset_covers_phase10_planning_category():
    _, cases = load_golden_dataset()

    planning_cases = [case for case in cases if case.category == EvaluationCategory.PLANNING]

    assert planning_cases
    assert any(case.expected_planner_used is True for case in planning_cases)
    assert any(case.expected_planner_used is False for case in planning_cases)
    assert any(case.expected_min_steps is not None for case in planning_cases)
    assert any(case.expected_plan_valid is not None for case in planning_cases)


def test_real_golden_dataset_covers_phase11_memory_advanced_category():
    _, cases = load_golden_dataset()

    memory_advanced_cases = [case for case in cases if case.category == EvaluationCategory.MEMORY_ADVANCED]

    assert memory_advanced_cases
    assert any(case.seed_memory_records for case in memory_advanced_cases)
    assert any(case.expected_top_memory_substring is not None for case in memory_advanced_cases)
    # The pre-existing Phase 3/6 MEM-001..004 ids must remain untouched
    # (MEM-002 preserved exactly, per the Phase 11 brief's explicit
    # instruction) -- the new Phase 11 cases use a distinct MEMA- prefix
    # specifically to avoid colliding with them.
    assert {"MEM-001", "MEM-002", "MEM-003", "MEM-004"} <= {case.id for case in cases}


def test_real_golden_dataset_covers_phase12_adversarial_category():
    _, cases = load_golden_dataset()

    adversarial_cases = [case for case in cases if case.category == EvaluationCategory.ADVERSARIAL]

    assert len(adversarial_cases) >= 6
    # The adversarial subset reuses existing evaluators -- every case
    # must set at least one expected_* field one of them dispatches on.
    for case in adversarial_cases:
        assert (
            case.expected_intent is not None
            or case.expected_planner_used is not None
            or case.expected_needs_clarification is not None
            or bool(case.seed_memory_records)
        ), f"{case.id} sets no evaluable expectation"


def test_multi_document_cases_require_all_expected_documents():
    _, cases = load_golden_dataset()

    multi_document_cases = [case for case in cases if case.category == EvaluationCategory.MULTI_DOCUMENT]

    assert multi_document_cases
    assert all(case.require_all_evidence_documents for case in multi_document_cases)
    assert all(len(case.expected_evidence_documents) >= 2 for case in multi_document_cases)


def test_contradiction_cases_cover_both_a_resolved_and_an_unresolved_conflict():
    _, cases = load_golden_dataset()

    resolutions = {
        case.expected_conflict_resolution
        for case in cases
        if case.category == EvaluationCategory.CONTRADICTION
    }

    assert "unresolved" in resolutions
    assert ("a" in resolutions) or ("b" in resolutions)


def test_real_golden_dataset_has_the_two_phase5_regression_cases():
    _, cases = load_golden_dataset()

    regression_cases = [case for case in cases if case.category == EvaluationCategory.REGRESSION]
    regression_ids = {case.id for case in regression_cases}

    assert "REG-001" in regression_ids  # percent-complement
    assert "REG-002" in regression_ids  # follow-up relevance

    percent_complement_case = next(case for case in regression_cases if case.id == "REG-001")
    assert percent_complement_case.expected_verification_action == "PASS"
    assert "75" in percent_complement_case.candidate_answer
    assert "25" in percent_complement_case.evidence_documents[0]["text"]


def test_missing_file_raises_dataset_error(tmp_path):
    with pytest.raises(DatasetError):
        load_golden_dataset(tmp_path / "does_not_exist.json")


def test_invalid_json_raises_dataset_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not valid json", encoding="utf-8")

    with pytest.raises(DatasetError):
        load_golden_dataset(path)


def test_missing_required_keys_raises_dataset_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"cases": []}), encoding="utf-8")

    with pytest.raises(DatasetError):
        load_golden_dataset(path)


def test_malformed_case_raises_dataset_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps({"dataset_version": "0.1", "cases": [{"id": "X-1", "category": "not_a_real_category", "question": "Hi"}]}),
        encoding="utf-8",
    )

    with pytest.raises(DatasetError):
        load_golden_dataset(path)


def test_duplicate_case_id_raises_dataset_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps({
            "dataset_version": "0.1",
            "cases": [
                {"id": "X-1", "category": "greeting", "question": "Hi"},
                {"id": "X-1", "category": "greeting", "question": "Hello"},
            ],
        }),
        encoding="utf-8",
    )

    with pytest.raises(DatasetError):
        load_golden_dataset(path)


def test_empty_case_list_raises_dataset_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"dataset_version": "0.1", "cases": []}), encoding="utf-8")

    with pytest.raises(DatasetError):
        load_golden_dataset(path)


def test_valid_minimal_dataset_loads(tmp_path):
    path = tmp_path / "good.json"
    path.write_text(
        json.dumps({"dataset_version": "0.1", "cases": [{"id": "X-1", "category": "greeting", "question": "Hi"}]}),
        encoding="utf-8",
    )

    version, cases = load_golden_dataset(path)

    assert version == "0.1"
    assert len(cases) == 1
