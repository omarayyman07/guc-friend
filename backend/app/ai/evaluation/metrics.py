"""
Pure metric functions -- no I/O, no framework calls, no imports from
production code. Each takes a list of EvaluationResult (or plain
numbers) and returns a small dict. Every function here is exercised
with hand-built fake results in test_evaluation_metrics.py, with no
network access needed, since this module doesn't touch any component
at all.

Contract between runner.py and this module: a result's `expected`/
`actual` dicts carry whichever of these keys are relevant to that
case -- a metric function only looks at cases where its key is present
in `expected`, ignoring the rest. This is what lets one flat
EvaluationResult serve every category without a metric accidentally
mixing unrelated cases together.
"""

from .models import EvaluationResult


def pass_rate(results: list[EvaluationResult]) -> float | None:

    if not results:
        return None

    return sum(1 for result in results if result.passed) / len(results)


def _cases_with_key(results: list[EvaluationResult], key: str) -> list[EvaluationResult]:
    return [result for result in results if key in result.expected]


def intent_accuracy(results: list[EvaluationResult]) -> dict:

    cases = _cases_with_key(results, "intent")

    if not cases:
        return {"accuracy": None, "total": 0, "correct": 0}

    correct = sum(1 for result in cases if result.actual.get("intent") == result.expected.get("intent"))

    return {"accuracy": correct / len(cases), "total": len(cases), "correct": correct}


def tool_selection_accuracy(results: list[EvaluationResult]) -> dict:
    """
    Compares expected vs actual pipeline (the deterministic proxy for
    "which tools would run" in this architecture -- see Phase 6 plan)
    and separately flags any case where a tool ran but none was
    expected ("unnecessary tool call").
    """

    cases = _cases_with_key(results, "pipeline")

    if not cases:
        return {"accuracy": None, "total": 0, "correct": 0, "unnecessary_tool_calls": 0}

    correct = sum(1 for result in cases if result.actual.get("pipeline") == result.expected.get("pipeline"))

    unnecessary = sum(
        1
        for result in cases
        if not result.expected.get("tools") and result.actual.get("tools")
    )

    return {
        "accuracy": correct / len(cases),
        "total": len(cases),
        "correct": correct,
        "unnecessary_tool_calls": unnecessary,
    }


def retrieval_recall_at_k(results: list[EvaluationResult], k: int) -> dict:
    """
    A case counts as a hit if any expected document-name substring
    appears in any of the top-k retrieved document names.
    """

    cases = _cases_with_key(results, "evidence_documents")

    if not cases:
        return {"recall": None, "total": 0, "hits": 0, "k": k}

    hits = 0

    for result in cases:

        expected_substrings = result.expected.get("evidence_documents", [])
        retrieved = result.actual.get("retrieved_documents", [])[:k]

        if any(
            any(expected in document for document in retrieved)
            for expected in expected_substrings
        ):
            hits += 1

    return {"recall": hits / len(cases), "total": len(cases), "hits": hits, "k": k}


def mean_reciprocal_rank(results: list[EvaluationResult]) -> dict:
    """
    MRR over the same retrieval cases Recall@K uses: 1/rank of the first
    retrieved document matching any expected name, 0 if none match.
    Optional per the brief ("MRR if useful") -- included since it's
    cheap and gives a finer-grained signal than Recall@K alone (e.g.
    distinguishing "hit at rank 1" from "hit at rank 5").
    """

    cases = _cases_with_key(results, "evidence_documents")

    if not cases:
        return {"mrr": None, "total": 0}

    reciprocal_ranks = []

    for result in cases:

        expected_substrings = result.expected.get("evidence_documents", [])
        retrieved = result.actual.get("retrieved_documents", [])

        rank = next(
            (index for index, document in enumerate(retrieved, start=1) if any(name in document for name in expected_substrings)),
            None,
        )

        reciprocal_ranks.append(1.0 / rank if rank else 0.0)

    return {"mrr": sum(reciprocal_ranks) / len(reciprocal_ranks), "total": len(cases)}


def contradiction_resolution_accuracy(results: list[EvaluationResult]) -> dict:

    cases = _cases_with_key(results, "conflict_resolution")

    if not cases:
        return {"accuracy": None, "total": 0, "correct": 0}

    correct = sum(1 for result in cases if result.actual.get("conflict_resolution") == result.expected.get("conflict_resolution"))

    return {"accuracy": correct / len(cases), "total": len(cases), "correct": correct}


def current_document_selection_accuracy(results: list[EvaluationResult]) -> dict:
    """How often the reranker correctly prefers the current (non-superseded, or explicitly-requested historical) document."""

    cases = _cases_with_key(results, "current_document")

    if not cases:
        return {"accuracy": None, "total": 0, "correct": 0}

    correct = sum(
        1
        for result in cases
        if result.actual.get("top_document") and result.expected.get("current_document") in result.actual["top_document"]
    )

    return {"accuracy": correct / len(cases), "total": len(cases), "correct": correct}


def verification_confusion_matrix(results: list[EvaluationResult]) -> dict:
    """
    "Positive" = the case expects verification to flag the answer
    (REVISE or FALLBACK, i.e. NOT a clean PASS). This is what makes
    "hallucination detection rate" and "verification accuracy" the
    same confusion matrix viewed from two angles.
    """

    cases = _cases_with_key(results, "verification_action")

    if not cases:
        return {"accuracy": None, "total": 0, "tp": 0, "tn": 0, "fp": 0, "fn": 0}

    tp = tn = fp = fn = 0

    for result in cases:

        expected_flagged = result.expected.get("verification_action") != "PASS"
        actual_flagged = result.actual.get("verification_action") != "PASS"

        if expected_flagged and actual_flagged:
            tp += 1
        elif not expected_flagged and not actual_flagged:
            tn += 1
        elif not expected_flagged and actual_flagged:
            fp += 1
        else:
            fn += 1

    total = len(cases)

    return {
        "accuracy": (tp + tn) / total,
        "total": total,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
    }


def hallucination_detection_rate(results: list[EvaluationResult]) -> dict:
    """Among cases explicitly labeled as containing a hallucination, how often it was actually caught."""

    cases = [result for result in results if result.expected.get("hallucination") is True]

    if not cases:
        return {"rate": None, "total": 0, "caught": 0}

    caught = sum(1 for result in cases if result.actual.get("hallucination_detected") is True)

    return {"rate": caught / len(cases), "total": len(cases), "caught": caught}


def memory_metrics(results: list[EvaluationResult]) -> dict:

    cases = _cases_with_key(results, "memory_retrieved")

    if not cases:
        return {"accuracy": None, "total": 0, "correct": 0, "false_positives": 0, "false_negatives": 0}

    correct = 0
    false_positives = 0  # retrieved when none was expected
    false_negatives = 0  # failed to retrieve when one was expected

    for result in cases:

        expected = result.expected.get("memory_retrieved")
        actual = result.actual.get("memory_retrieved")

        if expected == actual:
            correct += 1
        elif actual and not expected:
            false_positives += 1
        elif expected and not actual:
            false_negatives += 1

    return {
        "accuracy": correct / len(cases),
        "total": len(cases),
        "correct": correct,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
    }


def conversation_metrics(results: list[EvaluationResult]) -> dict:
    """
    Phase 9's conversation benchmark. Three independent measurements
    over whichever cases set the relevant expected_* field (a case can
    contribute to more than one):

    - clarification_accuracy: did needs_clarification match expectation
      (covers both "correctly resolved" and "correctly asked for
      clarification" cases together)?
    - ambiguity_detection_accuracy: RECALL specifically on the subset of
      cases that are genuinely ambiguous (expected_needs_clarification
      is True) -- "never hallucinate a referent" measured directly.
    - resolved_query_accuracy: among cases with an expected resolved-text
      substring, did the resolver both resolve (not clarify) AND produce
      that content?
    - topic_transition_accuracy: exact match against the expected
      CONTINUATION/RELATED/NEW/RETURN label.
    """

    clarification_cases = _cases_with_key(results, "needs_clarification")
    clarification_correct = sum(
        1 for result in clarification_cases
        if result.actual.get("needs_clarification") == result.expected.get("needs_clarification")
    )

    ambiguous_cases = [result for result in clarification_cases if result.expected.get("needs_clarification") is True]
    ambiguity_caught = sum(1 for result in ambiguous_cases if result.actual.get("needs_clarification") is True)

    resolved_cases = _cases_with_key(results, "resolved_question_contains")
    resolved_correct = 0

    for result in resolved_cases:

        resolved_text = (result.actual.get("resolved_text") or "").lower()
        expected_substrings = result.expected.get("resolved_question_contains", [])

        if resolved_text and all(substring.lower() in resolved_text for substring in expected_substrings):
            resolved_correct += 1

    transition_cases = _cases_with_key(results, "topic_transition")
    transition_correct = sum(
        1 for result in transition_cases
        if result.actual.get("topic_transition") == result.expected.get("topic_transition")
    )

    return {
        "clarification_accuracy": clarification_correct / len(clarification_cases) if clarification_cases else None,
        "clarification_total": len(clarification_cases),
        "ambiguity_detection_accuracy": ambiguity_caught / len(ambiguous_cases) if ambiguous_cases else None,
        "ambiguity_total": len(ambiguous_cases),
        "resolved_query_accuracy": resolved_correct / len(resolved_cases) if resolved_cases else None,
        "resolved_query_total": len(resolved_cases),
        "topic_transition_accuracy": transition_correct / len(transition_cases) if transition_cases else None,
        "topic_transition_total": len(transition_cases),
    }


def planning_metrics(results: list[EvaluationResult]) -> dict:
    """
    Phase 10's planning benchmark:

    - unnecessary_planning_rate: among cases that expect the planner NOT
      to fire (expected_planner_used=False), how often it fired anyway --
      the direct measurement Section 24 explicitly asks for.
    - decomposition_accuracy: among cases with an expected_min_steps,
      did decomposition produce at least that many real steps.
    - plan_validity_rate: among cases with an expected_plan_valid, did
      PlanValidator's actual verdict match.
    """

    used_cases = _cases_with_key(results, "planner_used")

    unnecessary = [result for result in used_cases if result.expected.get("planner_used") is False]
    unnecessary_fired = sum(1 for result in unnecessary if result.actual.get("planner_used") is True)

    correct_decision = sum(
        1 for result in used_cases if result.actual.get("planner_used") == result.expected.get("planner_used")
    )

    step_cases = _cases_with_key(results, "min_steps")
    decomposition_correct = sum(
        1 for result in step_cases if result.actual.get("step_count", 0) >= result.expected.get("min_steps", 0)
    )

    validity_cases = _cases_with_key(results, "plan_valid")
    validity_correct = sum(
        1 for result in validity_cases if result.actual.get("plan_valid") == result.expected.get("plan_valid")
    )

    return {
        "decision_accuracy": correct_decision / len(used_cases) if used_cases else None,
        "decision_total": len(used_cases),
        "unnecessary_planning_rate": unnecessary_fired / len(unnecessary) if unnecessary else None,
        "unnecessary_planning_total": len(unnecessary),
        "decomposition_accuracy": decomposition_correct / len(step_cases) if step_cases else None,
        "decomposition_total": len(step_cases),
        "plan_validity_rate": validity_correct / len(validity_cases) if validity_cases else None,
        "plan_validity_total": len(validity_cases),
    }


def memory_advanced_metrics(results: list[EvaluationResult]) -> dict:
    """
    Phase 11's advanced-memory benchmark, over the richer-seeded
    MEMORY_ADVANCED cases (distinct from Phase 6's original `memory_metrics()`,
    which still covers the plain seed_memories cases including MEM-002):

    - retrieval_accuracy: retrieved/not-retrieved verdict correctness.
    - ranking_accuracy: among cases asserting which memory should rank
      first among several candidates, how often ranking.rank_memories()
      actually put it there -- this is what proves the composite score
      (not just similarity) is doing real work.
    - count_accuracy: exact expected retrieved-count correctness.
    """

    retrieved_cases = _cases_with_key(results, "memory_advanced_retrieved")
    retrieved_correct = sum(
        1 for result in retrieved_cases
        if result.actual.get("memory_advanced_retrieved") == result.expected.get("memory_advanced_retrieved")
    )

    count_cases = _cases_with_key(results, "memory_advanced_count")
    count_correct = sum(
        1 for result in count_cases
        if result.actual.get("memory_advanced_retrieved_count") == result.expected.get("memory_advanced_count")
    )

    ranking_cases = _cases_with_key(results, "top_memory_substring")
    ranking_correct = sum(
        1 for result in ranking_cases
        if result.expected.get("top_memory_substring", "") in result.actual.get("top_memory_text", "")
    )

    return {
        "retrieval_accuracy": retrieved_correct / len(retrieved_cases) if retrieved_cases else None,
        "retrieval_total": len(retrieved_cases),
        "ranking_accuracy": ranking_correct / len(ranking_cases) if ranking_cases else None,
        "ranking_total": len(ranking_cases),
        "count_accuracy": count_correct / len(count_cases) if count_cases else None,
        "count_total": len(count_cases),
    }


def adversarial_metrics(results: list[EvaluationResult]) -> dict:
    """
    Phase 12's cross-cutting adversarial benchmark: the ADVERSARIAL
    category deliberately combines a hostile input with a normal
    expectation (a fake course code that must still route/plan safely, a
    misleading memory that must be rejected by the confidence floor, a
    prompt-injection memory that must be treated as data, mixed
    GUC/non-GUC that must not trigger the planner, ...). Each case reuses
    an existing evaluator (routing / planning / memory_advanced /
    conversation) -- this metric is simply the pass rate over that
    subset, so a regression anywhere in that hostile-input handling
    shows up as one number.
    """

    from .models import EvaluationCategory

    cases = [r for r in results if r.category == EvaluationCategory.ADVERSARIAL]

    if not cases:
        return {"pass_rate": None, "total": 0, "passed": 0, "failed": 0}

    passed = sum(1 for r in cases if r.passed)

    return {
        "pass_rate": passed / len(cases),
        "total": len(cases),
        "passed": passed,
        "failed": len(cases) - passed,
    }


def latency_percentiles(latencies_ms: list[float]) -> dict:

    values = sorted(value for value in latencies_ms if value is not None)

    if not values:
        return {"p50": None, "p95": None, "avg": None, "max": None, "count": 0}

    def _percentile(sorted_values: list[float], fraction: float) -> float:
        index = min(len(sorted_values) - 1, int(round(fraction * (len(sorted_values) - 1))))
        return sorted_values[index]

    return {
        "p50": round(_percentile(values, 0.5), 1),
        "p95": round(_percentile(values, 0.95), 1),
        "avg": round(sum(values) / len(values), 1),
        "max": round(max(values), 1),
        "count": len(values),
    }


def category_breakdown(results: list[EvaluationResult]) -> dict:
    """Pass/fail counts per category, regardless of which specific metric each category feeds."""

    breakdown: dict[str, dict] = {}

    for result in results:

        key = result.category.value
        bucket = breakdown.setdefault(key, {"total": 0, "passed": 0, "failed": 0})
        bucket["total"] += 1
        bucket["passed" if result.passed else "failed"] += 1

    for bucket in breakdown.values():
        bucket["pass_rate"] = bucket["passed"] / bucket["total"] if bucket["total"] else None

    return breakdown
