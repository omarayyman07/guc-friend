"""
Dispatches each golden-dataset case to the right evaluator, aggregates
metrics, applies regression thresholds, and produces a terminal + JSON
report. This module is never imported by app/main.py or the
orchestrator -- evaluation reads production components, production
code never reads evaluation.

    python -m app.ai.evaluation.runner                        offline, full dataset
    python -m app.ai.evaluation.runner --category verification
    python -m app.ai.evaluation.runner --live --max-cases 3   optional, bounded, real Groq
    python -m app.ai.evaluation.runner --save-baseline        write current results as the new baseline

Offline mode (the default, and the only mode pytest/CI should ever
run) never makes a network call: intent classification uses
llm_client=None (forcing the deterministic path even if a future
dataset edit accidentally added an ambiguous case), retrieval uses the
local embedding model + local Chroma with empty history (so the query
rewriter's zero-LLM-call fast path always applies), and memory/
verification/calculation are pure Python already. Live mode is the only
code path that touches Groq, and it is never invoked automatically.
"""

import argparse
import logging
import re
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .datasets import DatasetError, load_golden_dataset
from .models import EvaluationCase, EvaluationCategory, EvaluationResult, EvaluationSummary, ExternalFailure, LLMUsageSummary
from . import metrics
from . import reporters
from ..intent_classifier import classify
from ..orchestrator import GENERATION_FAILURE_ANSWER, RETRIEVAL_FAILURE_ANSWER, select_pipeline
from ..tools.calculator import CalculatorTool
from ..verification.service import VerificationService
from ...config import (
    EVAL_LIVE_MAX_CASES,
    EVAL_MIN_INTENT_ACCURACY,
    EVAL_MIN_PASS_RATE,
    EVAL_MIN_RETRIEVAL_RECALL_AT_3,
    EVAL_MIN_VERIFICATION_ACCURACY,
    MEMORY_MIN_RELEVANCE,
)

# Mirrors the fixed tool sequence app/ai/orchestrator.py actually
# executes for each pipeline (Phase 4: never a dynamic dispatch --
# always this exact, known mapping). memory_search is intentionally
# left out here: whether it fires depends on a resolved user_id, which
# is a Phase 3/4 integration detail orthogonal to pipeline-selection
# correctness, the thing this mapping evaluates.
_PIPELINE_TOOLS = {
    "greeting": [],
    "casual": [],
    "calculation_fast": ["calculator"],
    "knowledge": ["knowledge_search"],
    "comparison": ["knowledge_search"],
}

# A live case's answer matching one of these sentinels means retrieval/
# generation raised inside the orchestrator (which always catches and
# returns one of these rather than propagating) -- in this project's
# demonstrated experience that's essentially always a Groq quota/
# network issue, never an AI-quality problem, so it's reported as an
# external failure rather than counted against accuracy.
_INTERNAL_FAILURE_ANSWERS = {GENERATION_FAILURE_ANSWER, RETRIEVAL_FAILURE_ANSWER}


class _LogCollector(logging.Handler):

    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def _capture_logger(name: str):

    target = logging.getLogger(name)
    handler = _LogCollector()
    previous_level = target.level

    target.addHandler(handler)
    target.setLevel(logging.INFO)

    return target, handler, previous_level


def _release_logger(target, handler, previous_level):
    target.removeHandler(handler)
    target.setLevel(previous_level)


def _count_generation_events(records) -> int:
    return sum(1 for record in records if record.getMessage() in {"generation_started", "verification_revision_started"})


def _evaluate_routing(case: EvaluationCase, llm_client) -> tuple[dict, dict, list[str]]:

    expected: dict = {}
    actual: dict = {}
    failures: list[str] = []

    intent_result = classify(case.question, case.history, llm_client=llm_client)
    pipeline = select_pipeline(intent_result)
    tools = _PIPELINE_TOOLS.get(pipeline, [])

    if case.expected_intent is not None:
        expected["intent"] = case.expected_intent.value
        actual["intent"] = intent_result.intent.value
        if actual["intent"] != expected["intent"]:
            failures.append(f"intent: expected {expected['intent']}, got {actual['intent']} ({intent_result.reason})")

    if case.expected_pipeline is not None:
        expected["pipeline"] = case.expected_pipeline
        actual["pipeline"] = pipeline
        if pipeline != case.expected_pipeline:
            failures.append(f"pipeline: expected {case.expected_pipeline}, got {pipeline}")

    if case.expected_pipeline is not None or case.expected_tools:
        expected["tools"] = case.expected_tools
        actual["tools"] = tools
        if set(tools) != set(case.expected_tools):
            failures.append(f"tools: expected {case.expected_tools}, got {tools}")

    return expected, actual, failures


def _evaluate_calculation(case: EvaluationCase) -> tuple[dict, dict, list[str]]:

    calc_result = CalculatorTool().execute(text=case.question)
    expected = {"calculation_result": case.expected_calculation_result}
    actual = {"calculation_result": calc_result.get("result"), "success": calc_result["success"]}
    failures = []

    if not calc_result["success"]:
        failures.append(f"calculation failed: {calc_result.get('error')}")
    elif abs(calc_result["result"] - case.expected_calculation_result) > 1e-6:
        failures.append(f"calculation: expected {case.expected_calculation_result}, got {calc_result['result']}")

    return expected, actual, failures


def _evaluate_retrieval(case: EvaluationCase, retriever, reranker) -> tuple[dict, dict, list[str]]:

    candidates = retriever.retrieve(query=case.question, history=[])
    reranked = reranker.rerank(query=case.question, documents=candidates, top_k=5) if candidates else []
    retrieved_names = [document["document"] for document in reranked]

    expected = {"evidence_documents": case.expected_evidence_documents}
    actual = {"retrieved_documents": retrieved_names}
    failures = []

    if case.require_all_evidence_documents:

        missing = [
            expected_name
            for expected_name in case.expected_evidence_documents
            if not any(expected_name in name for name in retrieved_names)
        ]

        if missing:
            failures.append(f"multi-document retrieval: missing {missing} in {retrieved_names}")

    else:

        hit = any(
            any(expected_name in name for name in retrieved_names)
            for expected_name in case.expected_evidence_documents
        )

        if not hit:
            failures.append(f"retrieval: none of {case.expected_evidence_documents} found in {retrieved_names}")

    return expected, actual, failures


def _evaluate_contradiction(case: EvaluationCase) -> tuple[dict, dict, list[str]]:
    """Exercises the real production contradiction resolver directly on a hand-built evidence pair -- no ingestion/fixture store needed."""

    from ..context_manager import resolve_conflicts

    conflicts = resolve_conflicts(case.evidence_documents)
    resolution = conflicts[0]["resolution"] if conflicts else "no_conflict_detected"

    expected = {"conflict_resolution": case.expected_conflict_resolution}
    actual = {"conflict_resolution": resolution, "conflicts_detected": len(conflicts)}
    failures = []

    if resolution != case.expected_conflict_resolution:
        failures.append(f"contradiction: expected resolution {case.expected_conflict_resolution!r}, got {resolution!r}")

    return expected, actual, failures


def _evaluate_temporal(case: EvaluationCase, reranker) -> tuple[dict, dict, list[str]]:
    """Exercises the real reranker's temporal term directly on a hand-built evidence pair."""

    ranked = reranker.rerank(query=case.question, documents=list(case.evidence_documents), top_k=len(case.evidence_documents))
    top_document = ranked[0]["document"] if ranked else None

    expected = {"current_document": case.expected_current_document}
    actual = {"top_document": top_document}
    failures = []

    if not top_document or case.expected_current_document not in top_document:
        failures.append(f"temporal: expected {case.expected_current_document!r} to rank first, got {top_document!r}")

    return expected, actual, failures


def _evaluate_memory(case: EvaluationCase, embedding_model) -> tuple[dict, dict, list[str]]:

    from ...memory.database import MemoryDatabase
    from ...memory.retriever import MemoryRetriever

    with tempfile.TemporaryDirectory() as tmp_dir:

        database = MemoryDatabase(db_path=Path(tmp_dir) / "eval_memory.db")
        user_id = "eval-user"

        for fact in case.seed_memories:
            database.create_memory(
                user_id=user_id, category="semantic", memory=fact,
                embedding=embedding_model.embed_query(fact), importance="HIGH", confidence=0.9,
            )

        memory_retriever = MemoryRetriever(database, embedding_model)
        context = memory_retriever.retrieve(user_id, case.question, min_relevance=MEMORY_MIN_RELEVANCE)

    retrieved = len(context.memories) > 0

    expected = {"memory_retrieved": case.expected_memory_retrieved}
    actual = {"memory_retrieved": retrieved}
    failures = []

    if retrieved != case.expected_memory_retrieved:
        failures.append(f"memory: expected retrieved={case.expected_memory_retrieved}, got {retrieved}")
    elif case.expected_memory_substring and case.expected_memory_substring not in context.context_text:
        failures.append(f"memory: expected substring '{case.expected_memory_substring}' not found in retrieved text")

    return expected, actual, failures


def _evaluate_memory_advanced(case: EvaluationCase, embedding_model) -> tuple[dict, dict, list[str]]:
    """
    Phase 11: the same real-temp-database + real-embedding-model
    mechanism `_evaluate_memory()` already uses, extended with richer
    per-memory seeding (type/importance/confidence/source/age) so a
    case can exercise ranking.rank_memories() -- not just "was anything
    retrieved," but "was the RIGHT one ranked first" among several
    candidates. Never touches Groq; retrieval is pure local
    embedding + arithmetic.
    """

    from ...memory.database import MemoryDatabase
    from ...memory.retriever import MemoryRetriever

    with tempfile.TemporaryDirectory() as tmp_dir:

        database = MemoryDatabase(db_path=Path(tmp_dir) / "eval_memory_advanced.db")
        user_id = "eval-user"

        for record in case.seed_memory_records:

            text = record["memory"]
            created = database.create_memory(
                user_id=user_id,
                category=record.get("category", "semantic"),
                memory=text,
                embedding=embedding_model.embed_query(text),
                importance=record.get("importance", "MEDIUM"),
                confidence=record.get("confidence", 0.7),
                source=record.get("source", "inferred_strong"),
            )

            days_ago = record.get("created_days_ago")

            if days_ago:
                # Backdate created_at/last_used_at directly -- the only
                # way to exercise ranking's recency decay deterministically
                # without sleeping in a test.
                backdated = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
                with database._connect() as connection:
                    connection.execute(
                        "UPDATE memories SET created_at = ? WHERE id = ?", (backdated, created["id"])
                    )
                    connection.commit()

        memory_retriever = MemoryRetriever(database, embedding_model)
        context = memory_retriever.retrieve(user_id, case.question, min_relevance=MEMORY_MIN_RELEVANCE)

    retrieved_count = len(context.memories)

    expected: dict = {}
    actual: dict = {"memory_advanced_retrieved_count": retrieved_count}
    failures: list[str] = []

    if case.expected_memory_advanced_retrieved is not None:
        retrieved = retrieved_count > 0
        expected["memory_advanced_retrieved"] = case.expected_memory_advanced_retrieved
        actual["memory_advanced_retrieved"] = retrieved
        if retrieved != case.expected_memory_advanced_retrieved:
            failures.append(f"memory_advanced: expected retrieved={case.expected_memory_advanced_retrieved}, got {retrieved}")

    if case.expected_memory_count is not None:
        expected["memory_advanced_count"] = case.expected_memory_count
        if retrieved_count != case.expected_memory_count:
            failures.append(f"memory_advanced: expected {case.expected_memory_count} memories, got {retrieved_count}")

    if case.expected_top_memory_substring is not None:

        top_text = context.memories[0].memory if context.memories else ""
        expected["top_memory_substring"] = case.expected_top_memory_substring
        actual["top_memory_text"] = top_text

        if case.expected_top_memory_substring not in top_text:
            failures.append(
                f"memory_advanced: expected top-ranked memory to contain "
                f"'{case.expected_top_memory_substring}', got '{top_text}'"
            )

    return expected, actual, failures


def _evaluate_conversation(case: EvaluationCase) -> tuple[dict, dict, list[str]]:
    """
    Exercises the real, deterministic Phase 9 resolver directly --
    build_conversation_state(case.history) + ReferenceResolver().resolve()
    -- never the LLM QueryRewriter fallback tier, so this stays fully
    offline. A case can check needs_clarification, the resolved query's
    content, and/or the topic-transition classification independently.
    """

    from ..dialogue.resolver import ReferenceResolver
    from ..dialogue.state_builder import build_conversation_state

    state = build_conversation_state(case.history)
    result = ReferenceResolver().resolve(case.question, state)

    expected: dict = {}
    actual: dict = {}
    failures: list[str] = []

    if case.expected_needs_clarification is not None:
        expected["needs_clarification"] = case.expected_needs_clarification
        actual["needs_clarification"] = result.needs_clarification
        if result.needs_clarification != case.expected_needs_clarification:
            failures.append(
                f"needs_clarification: expected {case.expected_needs_clarification}, got {result.needs_clarification}"
            )

    if case.expected_resolved_question_contains:
        expected["resolved_question_contains"] = case.expected_resolved_question_contains
        actual["resolved_text"] = result.resolved_text
        if result.needs_clarification:
            failures.append("expected a resolved query but the resolver asked for clarification instead")
        else:
            missing = [
                substring
                for substring in case.expected_resolved_question_contains
                if substring.lower() not in (result.resolved_text or "").lower()
            ]
            if missing:
                failures.append(f"resolved question missing expected substrings: {missing}")

    if case.expected_topic_transition is not None:
        expected["topic_transition"] = case.expected_topic_transition
        actual["topic_transition"] = result.topic_transition.value
        if result.topic_transition.value != case.expected_topic_transition:
            failures.append(
                f"topic_transition: expected {case.expected_topic_transition}, got {result.topic_transition.value}"
            )

    return expected, actual, failures


def _evaluate_planning(case: EvaluationCase) -> tuple[dict, dict, list[str]]:
    """
    Exercises the real, deterministic Phase 10 planning-decision +
    decomposition + validation stack directly -- should_plan() +
    decompose() + PlanValidator.validate() -- never the real
    orchestrator or Groq, so this stays fully offline. `case.question`
    is treated as the already-Phase-9-resolved question, matching how
    the real orchestrator calls should_plan()/decompose() after context
    resolution.
    """

    from ..orchestrator import select_pipeline
    from ..planning.decision import should_plan
    from ..planning.decomposer import decompose
    from ..planning.models import Plan, PlanStep, StepKind
    from ..planning.validator import PlanValidator

    intent_result = classify(case.question, case.history, llm_client=None)
    pipeline = select_pipeline(intent_result)

    used, _reason = should_plan(case.question, intent_result, pipeline)

    expected: dict = {}
    actual: dict = {}
    failures: list[str] = []

    if case.expected_planner_used is not None:
        expected["planner_used"] = case.expected_planner_used
        actual["planner_used"] = used
        if used != case.expected_planner_used:
            failures.append(f"planner_used: expected {case.expected_planner_used}, got {used}")

    if not used:
        return expected, actual, failures

    real_steps, source = decompose(case.question, llm_client=None)
    actual["decomposition_source"] = source
    actual["step_count"] = len(real_steps)

    if case.expected_min_steps is not None:
        expected["min_steps"] = case.expected_min_steps
        if len(real_steps) < case.expected_min_steps:
            failures.append(f"decomposition: expected >= {case.expected_min_steps} steps, got {len(real_steps)}")

    if case.expected_plan_valid is not None and real_steps:

        steps = list(real_steps)
        steps.append(PlanStep(id=f"step_{len(steps) + 1}", purpose="combine", kind=StepKind.SYNTHESIS))
        steps.append(PlanStep(id=f"step_{len(steps) + 1}", purpose="verify", kind=StepKind.VERIFICATION))

        plan = Plan(original_question=case.question, resolved_question=case.question, goal="g", steps=steps)
        known_tools = {"knowledge_search", "calculator", "memory_search"}
        rejection_reasons = PlanValidator().validate(plan, known_tools)

        is_valid = not rejection_reasons
        expected["plan_valid"] = case.expected_plan_valid
        actual["plan_valid"] = is_valid

        if is_valid != case.expected_plan_valid:
            failures.append(f"plan_valid: expected {case.expected_plan_valid}, got {is_valid} ({rejection_reasons})")

    return expected, actual, failures


def _evaluate_verification(case: EvaluationCase, verification_service: VerificationService) -> tuple[dict, dict, list[str]]:

    result = verification_service.verify(
        question=case.question,
        answer=case.candidate_answer or "",
        evidence_documents=case.evidence_documents,
        memory_text=case.memory_text,
    )

    expected: dict = {"verification_action": case.expected_verification_action}
    actual: dict = {"verification_action": result.recommended_action.value, "hallucination_detected": result.hallucination_detected}
    failures = []

    if result.recommended_action.value != case.expected_verification_action:
        failures.append(
            f"verification: expected {case.expected_verification_action}, got {result.recommended_action.value} "
            f"(issues={result.issues})"
        )

    if case.expected_hallucination is not None:
        expected["hallucination"] = case.expected_hallucination
        if result.hallucination_detected != case.expected_hallucination:
            failures.append(f"hallucination: expected {case.expected_hallucination}, got {result.hallucination_detected}")

    return expected, actual, failures


def evaluate_case_offline(case: EvaluationCase, components: dict) -> EvaluationResult:
    """
    components: {"llm_client": ..., "retriever": ..., "reranker": ...,
    "embedding_model": ..., "verification_service": ...}. Each check
    below only runs when the case actually defines the relevant
    expected_* field, so one case can exercise more than one dimension
    (e.g. a routing case checks intent+pipeline+tools together from a
    single classify() call).
    """

    start = time.monotonic()
    expected: dict = {}
    actual: dict = {}
    failures: list[str] = []

    if case.expected_intent is not None or case.expected_pipeline is not None or case.expected_tools:
        partial_expected, partial_actual, partial_failures = _evaluate_routing(case, components["llm_client"])
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if case.expected_calculation_result is not None:
        partial_expected, partial_actual, partial_failures = _evaluate_calculation(case)
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if case.expected_evidence_documents:
        partial_expected, partial_actual, partial_failures = _evaluate_retrieval(case, components["retriever"], components["reranker"])
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if case.expected_memory_retrieved is not None:
        partial_expected, partial_actual, partial_failures = _evaluate_memory(case, components["embedding_model"])
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if case.expected_verification_action is not None:
        partial_expected, partial_actual, partial_failures = _evaluate_verification(case, components["verification_service"])
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if case.expected_conflict_resolution is not None:
        partial_expected, partial_actual, partial_failures = _evaluate_contradiction(case)
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if case.expected_current_document is not None:
        partial_expected, partial_actual, partial_failures = _evaluate_temporal(case, components["reranker"])
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if (
        case.expected_needs_clarification is not None
        or case.expected_resolved_question_contains
        or case.expected_topic_transition is not None
    ):
        partial_expected, partial_actual, partial_failures = _evaluate_conversation(case)
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if (
        case.expected_planner_used is not None
        or case.expected_min_steps is not None
        or case.expected_plan_valid is not None
    ):
        partial_expected, partial_actual, partial_failures = _evaluate_planning(case)
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    if case.seed_memory_records:
        partial_expected, partial_actual, partial_failures = _evaluate_memory_advanced(case, components["embedding_model"])
        expected.update(partial_expected)
        actual.update(partial_actual)
        failures.extend(partial_failures)

    latency_ms = round((time.monotonic() - start) * 1000, 3)

    return EvaluationResult(
        case_id=case.id,
        category=case.category,
        passed=not failures,
        expected=expected,
        actual=actual,
        failures=failures,
        latency_ms=latency_ms,
    )


def evaluate_case_live(case: EvaluationCase, orchestrator) -> tuple[EvaluationResult | None, ExternalFailure | None]:
    """Runs a requires_llm=True case through the real orchestrator. Cleans up its chat afterward regardless of outcome."""

    request_id = str(uuid.uuid4())
    chat_id, _ = orchestrator.resolve_chat(None)

    orch_logger, orch_handler, orch_level = _capture_logger("guc_friend.orchestrator")

    try:
        start = time.monotonic()
        result = orchestrator.process_message(chat_id, case.question, case.history, request_id=request_id)
        latency_ms = round((time.monotonic() - start) * 1000, 2)
    finally:
        _release_logger(orch_logger, orch_handler, orch_level)

    answer = result["answer"]

    if answer in _INTERNAL_FAILURE_ANSWERS:
        orchestrator.chat_service.delete_chat(chat_id)
        return None, ExternalFailure(case_id=case.id, reason=f"orchestrator returned internal failure answer: {answer!r}")

    llm_calls = _count_generation_events(orch_handler.records)

    expected: dict = {}
    actual: dict = {}
    failures: list[str] = []

    if case.expected_answer_contains:
        expected["answer_contains"] = case.expected_answer_contains
        actual["answer"] = answer
        missing = [substring for substring in case.expected_answer_contains if substring.lower() not in answer.lower()]
        if missing:
            failures.append(f"answer missing expected substrings: {missing}")

    if case.expected_evidence_documents:
        source_documents = [source["document"] for source in result["sources"]]
        expected["evidence_documents"] = case.expected_evidence_documents
        actual["retrieved_documents"] = source_documents
        hit = any(any(name in document for document in source_documents) for name in case.expected_evidence_documents)
        if not hit:
            failures.append(f"retrieval: none of {case.expected_evidence_documents} found in {source_documents}")

    orchestrator.chat_service.delete_chat(chat_id)

    evaluation_result = EvaluationResult(
        case_id=case.id,
        category=case.category,
        passed=not failures,
        expected=expected,
        actual=actual,
        failures=failures,
        latency_ms=latency_ms,
        llm_calls=llm_calls,
        request_id=request_id,
    )

    return evaluation_result, None


def _build_summary(
    mode: str,
    dataset_version: str,
    total_cases: int,
    results: list[EvaluationResult],
    external_failures: list[ExternalFailure],
    skipped_cases: int,
) -> EvaluationSummary:

    passed = sum(1 for result in results if result.passed)
    failed = len(results) - passed

    verification_confusion = metrics.verification_confusion_matrix(results)
    hallucination = metrics.hallucination_detection_rate(results)
    verification_metrics = {**verification_confusion, "hallucination_detection_rate": hallucination["rate"]}

    llm_call_counts = [result.llm_calls for result in results if result.llm_calls is not None]

    return EvaluationSummary(
        dataset_version=dataset_version,
        timestamp=datetime.now(timezone.utc).isoformat(),
        mode=mode,
        total_cases=total_cases,
        evaluated_cases=len(results),
        skipped_cases=skipped_cases,
        passed=passed,
        failed=failed,
        pass_rate=metrics.pass_rate(results),
        category_metrics=metrics.category_breakdown(results),
        intent_metrics=metrics.intent_accuracy(results),
        retrieval_metrics={
            "recall_at_1": metrics.retrieval_recall_at_k(results, 1)["recall"],
            "recall_at_3": metrics.retrieval_recall_at_k(results, 3)["recall"],
            "recall_at_5": metrics.retrieval_recall_at_k(results, 5)["recall"],
            "mrr": metrics.mean_reciprocal_rank(results)["mrr"],
        },
        verification_metrics=verification_metrics,
        tool_metrics=metrics.tool_selection_accuracy(results),
        memory_metrics=metrics.memory_metrics(results),
        knowledge_metrics={
            "contradiction_resolution_accuracy": metrics.contradiction_resolution_accuracy(results)["accuracy"],
            "current_document_selection_accuracy": metrics.current_document_selection_accuracy(results)["accuracy"],
        },
        conversation_metrics=metrics.conversation_metrics(results),
        planning_metrics=metrics.planning_metrics(results),
        memory_advanced_metrics=metrics.memory_advanced_metrics(results),
        adversarial_metrics=metrics.adversarial_metrics(results),
        latency_metrics=metrics.latency_percentiles([result.latency_ms for result in results if result.latency_ms is not None]),
        llm_usage=LLMUsageSummary(
            calls_recorded_for=len(llm_call_counts),
            total_calls=sum(llm_call_counts) if llm_call_counts else None,
            tokens_available=False,
        ),
        external_failures=external_failures,
        failures=[result for result in results if not result.passed],
    )


def _check_thresholds(summary: EvaluationSummary) -> list[str]:

    violations = []

    def _check(label, value, threshold):
        if value is not None and value < threshold:
            violations.append(f"{label} {value:.1%} is below the configured minimum {threshold:.1%}")

    _check("Pass rate", summary.pass_rate, EVAL_MIN_PASS_RATE)
    _check("Intent accuracy", summary.intent_metrics.get("accuracy"), EVAL_MIN_INTENT_ACCURACY)
    _check("Retrieval Recall@3", summary.retrieval_metrics.get("recall_at_3"), EVAL_MIN_RETRIEVAL_RECALL_AT_3)
    _check("Verification accuracy", summary.verification_metrics.get("accuracy"), EVAL_MIN_VERIFICATION_ACCURACY)

    return violations


def run_offline(cases: list[EvaluationCase], dataset_version: str, category: str | None = None) -> EvaluationSummary:

    filtered = [case for case in cases if category is None or case.category.value == category]
    offline_cases = [case for case in filtered if not case.requires_llm]
    skipped = len(filtered) - len(offline_cases)

    from app.main import retriever, reranker

    components = {
        "llm_client": None,
        "retriever": retriever,
        "reranker": reranker,
        "embedding_model": retriever.embedding_model,
        "verification_service": VerificationService(),
    }

    results = [evaluate_case_offline(case, components) for case in offline_cases]

    return _build_summary("offline", dataset_version, len(filtered), results, [], skipped)


def run_live(cases: list[EvaluationCase], dataset_version: str, category: str | None, max_cases: int) -> EvaluationSummary:

    from app.main import orchestrator

    filtered = [case for case in cases if category is None or case.category.value == category]
    live_cases = [case for case in filtered if case.requires_llm][:max_cases]
    skipped = len(filtered) - len(live_cases)

    results = []
    external_failures = []

    for case in live_cases:

        try:
            result, external_failure = evaluate_case_live(case, orchestrator)
        except Exception as error:
            external_failures.append(ExternalFailure(case_id=case.id, reason=str(error)))
            continue

        if external_failure is not None:
            external_failures.append(external_failure)
            print(f"  [external failure] {case.id}: {external_failure.reason}")
            continue

        results.append(result)

    return _build_summary("live", dataset_version, len(filtered), results, external_failures, skipped)


def main(argv=None) -> int:

    parser = argparse.ArgumentParser(description="GUC Friend evaluation runner")
    parser.add_argument("--category", default=None, help="Restrict to one EvaluationCategory value (e.g. verification, retrieval)")
    parser.add_argument("--live", action="store_true", help="Also run the small, bounded set of requires_llm cases against the real stack")
    parser.add_argument("--max-cases", type=int, default=EVAL_LIVE_MAX_CASES, help="Cap on how many live cases to run")
    parser.add_argument("--save-baseline", action="store_true", help="Save this run's results as the new baseline (never done automatically)")
    parser.add_argument("--json-path", default=None, help="Override where the JSON report is written")
    args = parser.parse_args(argv)

    try:
        dataset_version, cases = load_golden_dataset()
    except DatasetError as error:
        print(f"Failed to load golden dataset: {error}")
        return 2

    summary = run_offline(cases, dataset_version, category=args.category)

    if args.live:
        print(f"\nRunning live evaluation (max {args.max_cases} cases)...\n")
        live_summary = run_live(cases, dataset_version, args.category, args.max_cases)

        if live_summary.evaluated_cases:
            # At least one live case actually completed -- the live
            # summary (which also carries any external failures) becomes
            # the reported result.
            summary = live_summary
        else:
            # Every attempted live case was an external failure (e.g.
            # Groq quota) -- the offline summary is still the more
            # informative report, but the external failures must not be
            # silently dropped just because none of them became a real
            # evaluated case (Step 12's explicit requirement).
            summary.external_failures = live_summary.external_failures
            summary.mode = "offline (live attempted, 0 cases completed)"

    baseline = reporters.load_baseline()

    reporters.print_terminal_report(summary, baseline=baseline)

    json_path = Path(args.json_path) if args.json_path else None
    written_path = reporters.write_json_report(summary, json_path)
    print(f"\nJSON report written to {written_path}")

    if baseline is None:
        reporters.save_baseline(summary)
        print("No baseline existed -- this run's results were saved as the new baseline.")
    elif args.save_baseline:
        reporters.save_baseline(summary)
        print("Baseline updated (--save-baseline).")

    violations = _check_thresholds(summary)
    summary.threshold_violations = violations

    if violations:
        print("\nThreshold violations:")
        for violation in violations:
            print(f"  - {violation}")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
