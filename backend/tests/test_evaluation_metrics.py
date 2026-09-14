"""
Pure tests for metric calculations -- hand-built fake EvaluationResult
data, no production components, no network.
"""

from app.ai.evaluation import metrics
from app.ai.evaluation.models import EvaluationResult


def _result(case_id, category, passed, expected=None, actual=None, latency_ms=None):
    return EvaluationResult(
        case_id=case_id, category=category, passed=passed,
        expected=expected or {}, actual=actual or {}, latency_ms=latency_ms,
    )


def test_pass_rate_basic():
    results = [_result("A", "greeting", True), _result("B", "greeting", False), _result("C", "greeting", True)]

    assert metrics.pass_rate(results) == 2 / 3


def test_pass_rate_empty_is_none():
    assert metrics.pass_rate([]) is None


def test_intent_accuracy_only_counts_intent_cases():
    results = [
        _result("A", "greeting", True, expected={"intent": "GREETING"}, actual={"intent": "GREETING"}),
        _result("B", "greeting", False, expected={"intent": "GREETING"}, actual={"intent": "CASUAL_CONVERSATION"}),
        _result("C", "calculation", True, expected={"calculation_result": 36.0}, actual={"calculation_result": 36.0}),
    ]

    result = metrics.intent_accuracy(results)

    assert result["total"] == 2  # only A and B have "intent" in expected
    assert result["correct"] == 1
    assert result["accuracy"] == 0.5


def test_intent_accuracy_no_cases_is_none():
    result = metrics.intent_accuracy([_result("A", "calculation", True)])

    assert result["accuracy"] is None
    assert result["total"] == 0


def test_tool_selection_accuracy_and_unnecessary_calls():
    results = [
        _result("A", "tool_selection", True, expected={"pipeline": "greeting", "tools": []}, actual={"pipeline": "greeting", "tools": []}),
        _result("B", "tool_selection", False, expected={"pipeline": "greeting", "tools": []}, actual={"pipeline": "greeting", "tools": ["calculator"]}),
        _result("C", "tool_selection", True, expected={"pipeline": "knowledge", "tools": ["knowledge_search"]}, actual={"pipeline": "knowledge", "tools": ["knowledge_search"]}),
    ]

    result = metrics.tool_selection_accuracy(results)

    assert result["total"] == 3
    assert result["unnecessary_tool_calls"] == 1  # case B: no tool expected, but one ran


def test_retrieval_recall_at_k_hit_and_miss():
    results = [
        _result("A", "retrieval", True, expected={"evidence_documents": ["MATH301"]}, actual={"retrieved_documents": ["MATH301_Winter2025", "Other.pdf"]}),
        _result("B", "retrieval", False, expected={"evidence_documents": ["MATH301"]}, actual={"retrieved_documents": ["Unrelated.pdf"]}),
    ]

    recall_1 = metrics.retrieval_recall_at_k(results, 1)
    recall_5 = metrics.retrieval_recall_at_k(results, 5)

    assert recall_1["hits"] == 1
    assert recall_1["recall"] == 0.5
    assert recall_5["recall"] == 0.5  # case B never has a hit regardless of k


def test_verification_confusion_matrix_all_quadrants():
    results = [
        _result("TP", "verification", True, expected={"verification_action": "REVISE"}, actual={"verification_action": "REVISE"}),
        _result("TN", "verification", True, expected={"verification_action": "PASS"}, actual={"verification_action": "PASS"}),
        _result("FP", "verification", False, expected={"verification_action": "PASS"}, actual={"verification_action": "REVISE"}),
        _result("FN", "verification", False, expected={"verification_action": "REVISE"}, actual={"verification_action": "PASS"}),
    ]

    matrix = metrics.verification_confusion_matrix(results)

    assert matrix == {"accuracy": 0.5, "total": 4, "tp": 1, "tn": 1, "fp": 1, "fn": 1}


def test_hallucination_detection_rate():
    results = [
        _result("A", "hallucination", True, expected={"hallucination": True}, actual={"hallucination_detected": True}),
        _result("B", "hallucination", False, expected={"hallucination": True}, actual={"hallucination_detected": False}),
        _result("C", "verification", True, expected={"verification_action": "PASS"}, actual={"verification_action": "PASS"}),
    ]

    rate = metrics.hallucination_detection_rate(results)

    assert rate["total"] == 2
    assert rate["caught"] == 1
    assert rate["rate"] == 0.5


def test_memory_metrics_false_positive_and_negative():
    results = [
        _result("TP", "memory", True, expected={"memory_retrieved": True}, actual={"memory_retrieved": True}),
        _result("FP", "memory", False, expected={"memory_retrieved": False}, actual={"memory_retrieved": True}),
        _result("FN", "memory", False, expected={"memory_retrieved": True}, actual={"memory_retrieved": False}),
        _result("TN", "memory", True, expected={"memory_retrieved": False}, actual={"memory_retrieved": False}),
    ]

    result = metrics.memory_metrics(results)

    assert result["correct"] == 2
    assert result["false_positives"] == 1
    assert result["false_negatives"] == 1
    assert result["accuracy"] == 0.5


def test_latency_percentiles():
    values = [10, 20, 30, 40, 100]

    result = metrics.latency_percentiles(values)

    assert result["count"] == 5
    assert result["max"] == 100
    assert result["avg"] == 40.0
    assert result["p50"] == 30  # median of 5 sorted values


def test_latency_percentiles_empty_is_none():
    result = metrics.latency_percentiles([])

    assert result["p50"] is None
    assert result["count"] == 0


def test_category_breakdown_counts_pass_and_fail_per_category():
    results = [
        _result("A", "greeting", True),
        _result("B", "greeting", True),
        _result("C", "calculation", False),
    ]

    breakdown = metrics.category_breakdown(results)

    assert breakdown["greeting"] == {"total": 2, "passed": 2, "failed": 0, "pass_rate": 1.0}
    assert breakdown["calculation"]["pass_rate"] == 0.0


def test_mean_reciprocal_rank_rewards_earlier_hits():
    results = [
        _result("A", "retrieval", True, expected={"evidence_documents": ["doc1"]},
                actual={"retrieved_documents": ["doc1.pdf", "doc2.pdf"]}),
        _result("B", "retrieval", True, expected={"evidence_documents": ["doc3"]},
                actual={"retrieved_documents": ["doc2.pdf", "doc3.pdf"]}),
    ]

    result = metrics.mean_reciprocal_rank(results)

    assert result["mrr"] == (1.0 + 0.5) / 2


def test_mean_reciprocal_rank_zero_for_no_hit():
    results = [
        _result("A", "retrieval", False, expected={"evidence_documents": ["doc1"]},
                actual={"retrieved_documents": ["other.pdf"]}),
    ]

    assert metrics.mean_reciprocal_rank(results)["mrr"] == 0.0


def test_mean_reciprocal_rank_empty_is_none():
    assert metrics.mean_reciprocal_rank([])["mrr"] is None


def test_contradiction_resolution_accuracy():
    results = [
        _result("A", "contradiction", True, expected={"conflict_resolution": "b"}, actual={"conflict_resolution": "b"}),
        _result("B", "contradiction", False, expected={"conflict_resolution": "a"}, actual={"conflict_resolution": "unresolved"}),
    ]

    result = metrics.contradiction_resolution_accuracy(results)

    assert result == {"accuracy": 0.5, "total": 2, "correct": 1}


def test_contradiction_resolution_accuracy_empty_is_none():
    assert metrics.contradiction_resolution_accuracy([])["accuracy"] is None


def test_current_document_selection_accuracy():
    results = [
        _result("A", "temporal", True, expected={"current_document": "new.pdf"}, actual={"top_document": "new.pdf"}),
        _result("B", "temporal", False, expected={"current_document": "new.pdf"}, actual={"top_document": "old.pdf"}),
    ]

    result = metrics.current_document_selection_accuracy(results)

    assert result == {"accuracy": 0.5, "total": 2, "correct": 1}


# ---------------------------------------------------------------------
# Phase 9: conversation intelligence
# ---------------------------------------------------------------------

def test_conversation_metrics_empty_is_all_none():
    result = metrics.conversation_metrics([])

    assert result["clarification_accuracy"] is None
    assert result["ambiguity_detection_accuracy"] is None
    assert result["resolved_query_accuracy"] is None
    assert result["topic_transition_accuracy"] is None


def test_conversation_clarification_accuracy_counts_both_directions():
    results = [
        _result("A", "conversation", True, expected={"needs_clarification": False}, actual={"needs_clarification": False}),
        _result("B", "conversation", True, expected={"needs_clarification": True}, actual={"needs_clarification": True}),
        _result("C", "conversation", False, expected={"needs_clarification": False}, actual={"needs_clarification": True}),
    ]

    result = metrics.conversation_metrics(results)

    assert result["clarification_total"] == 3
    assert result["clarification_accuracy"] == 2 / 3


def test_conversation_ambiguity_detection_is_recall_on_the_ambiguous_subset_only():
    results = [
        # Not ambiguous -- excluded from the ambiguity-detection denominator.
        _result("A", "conversation", True, expected={"needs_clarification": False}, actual={"needs_clarification": False}),
        # Ambiguous and correctly caught.
        _result("B", "conversation", True, expected={"needs_clarification": True}, actual={"needs_clarification": True}),
        # Ambiguous but missed (hallucinated a referent instead of asking).
        _result("C", "conversation", False, expected={"needs_clarification": True}, actual={"needs_clarification": False}),
    ]

    result = metrics.conversation_metrics(results)

    assert result["ambiguity_total"] == 2
    assert result["ambiguity_detection_accuracy"] == 0.5


def test_conversation_resolved_query_accuracy_requires_no_clarification_and_all_substrings():
    results = [
        _result(
            "A", "conversation", True,
            expected={"resolved_question_contains": ["MATH 301"]},
            actual={"resolved_text": "What about MATH 301? (referring to: MATH 301)"},
        ),
        _result(
            "B", "conversation", False,
            expected={"resolved_question_contains": ["CSEN 301"]},
            actual={"resolved_text": "What about MATH 301? (referring to: MATH 301)"},
        ),
        # Resolver asked for clarification instead of resolving -- must not count as correct.
        _result(
            "C", "conversation", False,
            expected={"resolved_question_contains": ["MATH 301"], "needs_clarification": False},
            actual={"resolved_text": None, "needs_clarification": True},
        ),
    ]

    result = metrics.conversation_metrics(results)

    assert result["resolved_query_total"] == 3
    assert result["resolved_query_accuracy"] == 1 / 3


# ---------------------------------------------------------------------
# Phase 10: bounded planning
# ---------------------------------------------------------------------

def test_planning_metrics_empty_is_all_none():
    result = metrics.planning_metrics([])

    assert result["decision_accuracy"] is None
    assert result["unnecessary_planning_rate"] is None
    assert result["decomposition_accuracy"] is None
    assert result["plan_validity_rate"] is None


def test_planning_decision_accuracy():
    results = [
        _result("A", "planning", True, expected={"planner_used": False}, actual={"planner_used": False}),
        _result("B", "planning", True, expected={"planner_used": True}, actual={"planner_used": True}),
        _result("C", "planning", False, expected={"planner_used": True}, actual={"planner_used": False}),
    ]

    result = metrics.planning_metrics(results)

    assert result["decision_total"] == 3
    assert result["decision_accuracy"] == 2 / 3


def test_unnecessary_planning_rate_only_counts_cases_expecting_no_planner():
    results = [
        # Expected no planner, planner correctly stayed out.
        _result("A", "planning", True, expected={"planner_used": False}, actual={"planner_used": False}),
        # Expected no planner, but it fired anyway -- unnecessary planning.
        _result("B", "planning", False, expected={"planner_used": False}, actual={"planner_used": True}),
        # Expected planner to fire -- irrelevant to this specific rate.
        _result("C", "planning", True, expected={"planner_used": True}, actual={"planner_used": True}),
    ]

    result = metrics.planning_metrics(results)

    assert result["unnecessary_planning_total"] == 2
    assert result["unnecessary_planning_rate"] == 0.5


def test_decomposition_accuracy():
    results = [
        _result("A", "planning", True, expected={"min_steps": 2}, actual={"step_count": 3}),
        _result("B", "planning", False, expected={"min_steps": 3}, actual={"step_count": 1}),
    ]

    result = metrics.planning_metrics(results)

    assert result["decomposition_total"] == 2
    assert result["decomposition_accuracy"] == 0.5


def test_plan_validity_rate():
    results = [
        _result("A", "planning", True, expected={"plan_valid": True}, actual={"plan_valid": True}),
        _result("B", "planning", False, expected={"plan_valid": True}, actual={"plan_valid": False}),
    ]

    result = metrics.planning_metrics(results)

    assert result["plan_validity_total"] == 2
    assert result["plan_validity_rate"] == 0.5


def test_conversation_topic_transition_accuracy():
    results = [
        _result("A", "conversation", True, expected={"topic_transition": "continuation"}, actual={"topic_transition": "continuation"}),
        _result("B", "conversation", False, expected={"topic_transition": "return"}, actual={"topic_transition": "related"}),
    ]

    result = metrics.conversation_metrics(results)

    assert result["topic_transition_total"] == 2
    assert result["topic_transition_accuracy"] == 0.5


# ---------------------------------------------------------------------
# Phase 11: advanced memory
# ---------------------------------------------------------------------

def test_memory_advanced_metrics_empty_is_all_none():
    result = metrics.memory_advanced_metrics([])

    assert result["retrieval_accuracy"] is None
    assert result["ranking_accuracy"] is None
    assert result["count_accuracy"] is None


def test_memory_advanced_retrieval_accuracy():
    results = [
        _result("A", "memory_advanced", True, expected={"memory_advanced_retrieved": True}, actual={"memory_advanced_retrieved": True}),
        _result("B", "memory_advanced", False, expected={"memory_advanced_retrieved": False}, actual={"memory_advanced_retrieved": True}),
    ]

    result = metrics.memory_advanced_metrics(results)

    assert result["retrieval_total"] == 2
    assert result["retrieval_accuracy"] == 0.5


def test_memory_advanced_ranking_accuracy():
    results = [
        _result(
            "A", "memory_advanced", True,
            expected={"top_memory_substring": "Computer Engineering"},
            actual={"top_memory_text": "The student is a Computer Engineering major."},
        ),
        _result(
            "B", "memory_advanced", False,
            expected={"top_memory_substring": "Computer Engineering"},
            actual={"top_memory_text": "The student once considered switching majors."},
        ),
    ]

    result = metrics.memory_advanced_metrics(results)

    assert result["ranking_total"] == 2
    assert result["ranking_accuracy"] == 0.5


def test_memory_advanced_count_accuracy():
    results = [
        _result("A", "memory_advanced", True, expected={"memory_advanced_count": 1}, actual={"memory_advanced_retrieved_count": 1}),
        _result("B", "memory_advanced", False, expected={"memory_advanced_count": 2}, actual={"memory_advanced_retrieved_count": 1}),
    ]

    result = metrics.memory_advanced_metrics(results)

    assert result["count_total"] == 2
    assert result["count_accuracy"] == 0.5


# ---------------------------------------------------------------------
# Phase 12: adversarial (cross-cutting pass rate over the subset)
# ---------------------------------------------------------------------

def test_adversarial_metrics_empty_is_none():
    result = metrics.adversarial_metrics([])

    assert result == {"pass_rate": None, "total": 0, "passed": 0, "failed": 0}


def test_adversarial_metrics_only_counts_adversarial_category():
    results = [
        _result("ADV-1", "adversarial", True),
        _result("ADV-2", "adversarial", False),
        _result("ADV-3", "adversarial", True),
        # A failing case in another category must not drag the number down.
        _result("PLAN-9", "planning", False),
    ]

    result = metrics.adversarial_metrics(results)

    assert result["total"] == 3
    assert result["passed"] == 2
    assert result["failed"] == 1
    assert result["pass_rate"] == 2 / 3
