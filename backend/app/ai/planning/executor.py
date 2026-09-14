"""
Bounded plan execution (Sections 5, 6, 7, 8, 16, 17, 18, 19). Every step
runs through the SAME ToolRegistry + ToolCallBudget the orchestrator
already created for this request -- never a second execution path, and
Phase 4's duplicate-call/hard-cap protection applies uniformly whether a
tool call came from planning or the normal single-shot path.

Independent steps are correctly identified via the dependency graph
(_topological_order) but executed sequentially. Real concurrency is
deliberately out of scope this phase -- correctness first, and this is a
local, low-QPS app where a few sequential tool calls (bounded by
PLANNER_MAX_TOOL_CALLS) cost at most a few hundred milliseconds each,
not seconds; the complexity of a thread/async pool would not be
justified by the actual latency it could save here.

Real conflict detection between multiple evidence sources stays entirely
in the existing app/ai/context_manager.py's resolve_conflicts(), run
downstream (unchanged) on the plan's merged `documents` -- this executor
does not attempt to duplicate that at the per-step level; a single
retrieval step's own evidence cannot conflict with itself.
"""

import time

from .models import (
    EvidenceGapStatus,
    Plan,
    PlanRunResult,
    PlanStep,
    PlanTerminationReason,
    StepKind,
    StepStatus,
)
from ..tools.models import ToolRequest
from ..tools.registry import ToolCallBudget, ToolRegistry
from ...config import (
    MIN_RETRIEVAL_CONFIDENCE_SCORE,
    PLANNER_MAX_REPLANS,
    PLANNER_MAX_RETRIEVAL_ROUNDS,
    PLANNER_MAX_TOOL_CALLS,
    PLANNER_TIMEOUT,
)
from ...observability.logging import get_logger
from ...rag.normalization import normalize_course_code

logger = get_logger("planner")


def _topological_order(plan: Plan) -> list[PlanStep]:
    """Dependencies before dependents. Independent steps keep their original relative order."""

    by_id = {step.id: step for step in plan.steps}
    visited: set[str] = set()
    ordered: list[PlanStep] = []

    def _visit(step: PlanStep):

        if step.id in visited:
            return

        visited.add(step.id)

        for dependency_id in step.depends_on:
            dependency = by_id.get(dependency_id)
            if dependency is not None:
                _visit(dependency)

        ordered.append(step)

    for step in plan.steps:
        _visit(step)

    return ordered


def _classify_retrieval_gap(tool_result) -> EvidenceGapStatus:

    if not tool_result.success:
        return EvidenceGapStatus.FAILED

    documents = (tool_result.result or {}).get("documents", [])

    if not documents:
        return EvidenceGapStatus.NOT_FOUND

    best_score = max((document.get("rerank_score", 0.0) for document in documents), default=0.0)

    if best_score < MIN_RETRIEVAL_CONFIDENCE_SCORE:
        return EvidenceGapStatus.INSUFFICIENT

    return EvidenceGapStatus.SUFFICIENT


def _broadened_query(original_query: str) -> str | None:
    """
    One bounded, deterministic broadening for a single replan attempt --
    never a blind repeat of the failed query (Section 8). Returns None
    when no distinct broadened form exists, so the caller can never
    accidentally retry with an identical string.
    """

    canonical = normalize_course_code(original_query)

    if canonical and canonical not in original_query:
        return f"What are the policies for {canonical}?"

    words = original_query.rstrip("?").split()

    if len(words) > 3:
        broadened = " ".join(words[:-1]) + "?"
        if broadened != original_query:
            return broadened

    return None


class PlanExecutor:

    def run(
        self,
        plan: Plan,
        tool_registry: ToolRegistry,
        budget: ToolCallBudget,
        user_id: str | None,
        request_id: str | None,
        log_extra: dict,
    ) -> PlanRunResult:

        start = time.monotonic()
        log_extra = dict(log_extra or {})

        collected_documents: list[dict] = []
        seen_document_keys: set[tuple] = set()
        memory_snippets: list[str] = []

        tool_calls_made = 0
        retrieval_rounds = 0
        termination_reason = PlanTerminationReason.COMPLETED

        for step in _topological_order(plan):

            if time.monotonic() - start > PLANNER_TIMEOUT:
                termination_reason = PlanTerminationReason.TIMEOUT
                step.status = StepStatus.SKIPPED
                break

            if step.kind in (StepKind.SYNTHESIS, StepKind.VERIFICATION):
                # Internal markers, never a tool call. SYNTHESIS's actual
                # merge is the incremental dedup below; VERIFICATION is a
                # structural no-op -- real verification runs exactly
                # once, downstream, on the merged evidence (see
                # planner.py's module docstring).
                step.status = StepStatus.SUCCEEDED
                continue

            if tool_calls_made >= PLANNER_MAX_TOOL_CALLS:
                termination_reason = PlanTerminationReason.BUDGET_EXHAUSTED_TOOL_CALLS
                step.status = StepStatus.SKIPPED
                break

            if step.kind == StepKind.RETRIEVAL and retrieval_rounds >= PLANNER_MAX_RETRIEVAL_ROUNDS:
                termination_reason = PlanTerminationReason.BUDGET_EXHAUSTED_RETRIEVAL_ROUNDS
                step.status = StepStatus.SKIPPED
                break

            step.status = StepStatus.RUNNING
            logger.info("plan_step_started", extra={**log_extra, "step_id": step.id, "kind": step.kind.value})

            documents, gap_status, error = self._execute_step(step, tool_registry, budget, user_id, request_id, log_extra)
            tool_calls_made += 1

            if step.kind == StepKind.RETRIEVAL:
                retrieval_rounds += 1

            if (
                step.kind == StepKind.RETRIEVAL
                and gap_status in (EvidenceGapStatus.INSUFFICIENT, EvidenceGapStatus.NOT_FOUND)
                and plan.replans_used < PLANNER_MAX_REPLANS
                and tool_calls_made < PLANNER_MAX_TOOL_CALLS
                and retrieval_rounds < PLANNER_MAX_RETRIEVAL_ROUNDS
            ):

                broadened = _broadened_query(step.input.get("query", ""))

                if broadened is not None:

                    plan.replans_used += 1
                    logger.info(
                        "replan_started",
                        extra={**log_extra, "step_id": step.id, "replans_used": plan.replans_used},
                    )

                    retry_step = step.model_copy(update={"input": {"query": broadened}})
                    documents, gap_status, error = self._execute_step(
                        retry_step, tool_registry, budget, user_id, request_id, log_extra
                    )
                    tool_calls_made += 1
                    retrieval_rounds += 1

            step.gap_status = gap_status
            step.error = error
            step.evidence_count = len(documents)
            step.status = StepStatus.FAILED if gap_status == EvidenceGapStatus.FAILED else StepStatus.SUCCEEDED

            logger.info(
                "plan_step_completed" if step.status == StepStatus.SUCCEEDED else "plan_step_failed",
                extra={
                    **log_extra,
                    "step_id": step.id,
                    "gap_status": gap_status.value,
                    "evidence_count": step.evidence_count,
                },
            )

            if step.kind == StepKind.MEMORY:

                for document in documents:
                    text = document.get("text")
                    if text:
                        memory_snippets.append(text)

                continue

            for document in documents:

                key = (document.get("document"), document.get("page"), document.get("chunk_id"))

                if key in seen_document_keys:
                    continue

                seen_document_keys.add(key)
                collected_documents.append({**document, "plan_step_id": step.id})

        if not collected_documents:
            overall_gap_status = EvidenceGapStatus.NOT_FOUND
            if termination_reason == PlanTerminationReason.COMPLETED:
                termination_reason = PlanTerminationReason.NO_EVIDENCE_FOUND
        elif any(step.status == StepStatus.FAILED for step in plan.steps):
            overall_gap_status = EvidenceGapStatus.INSUFFICIENT
        else:
            overall_gap_status = EvidenceGapStatus.SUFFICIENT

        duration_ms = round((time.monotonic() - start) * 1000)

        logger.info(
            "plan_completed",
            extra={
                **log_extra,
                "termination_reason": termination_reason.value,
                "steps_executed": sum(
                    1 for step in plan.steps if step.status in (StepStatus.SUCCEEDED, StepStatus.FAILED)
                ),
                "tool_calls_made": tool_calls_made,
                "retrieval_rounds": retrieval_rounds,
                "replans_used": plan.replans_used,
                "duration_ms": duration_ms,
                "overall_gap_status": overall_gap_status.value,
            },
        )

        return PlanRunResult(
            plan=plan,
            documents=collected_documents,
            candidate_count=len(collected_documents),
            memory_snippets=memory_snippets,
            termination_reason=termination_reason,
            overall_gap_status=overall_gap_status,
            tool_calls_made=tool_calls_made,
            retrieval_rounds=retrieval_rounds,
            duration_ms=duration_ms,
        )

    def _execute_step(
        self, step: PlanStep, tool_registry: ToolRegistry, budget: ToolCallBudget,
        user_id: str | None, request_id: str | None, log_extra: dict,
    ) -> tuple[list[dict], EvidenceGapStatus, str | None]:
        """Returns (documents, gap_status, error). Never raises."""

        try:

            if step.kind == StepKind.RETRIEVAL:

                tool_result = tool_registry.execute(
                    ToolRequest(
                        tool_name="knowledge_search",
                        arguments={"query": step.input.get("query", "")},
                        request_id=request_id,
                        log_extra=log_extra,
                    ),
                    budget=budget,
                )

                gap_status = _classify_retrieval_gap(tool_result)
                documents = (tool_result.result or {}).get("documents", []) if tool_result.success else []

                return documents, gap_status, tool_result.error

            if step.kind == StepKind.CALCULATION:

                tool_result = tool_registry.execute(
                    ToolRequest(
                        tool_name="calculator",
                        arguments={"text": step.input.get("text", "")},
                        request_id=request_id,
                        log_extra=log_extra,
                    ),
                    budget=budget,
                )

                if not tool_result.success:
                    return [], EvidenceGapStatus.FAILED, tool_result.error

                document = {
                    "document": "Calculator",
                    "page": None,
                    "chunk_id": f"calculator_{step.id}",
                    "text": f"{tool_result.metadata.get('expression')} = {tool_result.result}",
                    "rerank_score": 1.0,
                }

                return [document], EvidenceGapStatus.SUFFICIENT, None

            if step.kind == StepKind.MEMORY:

                if not user_id:
                    return [], EvidenceGapStatus.NOT_FOUND, None

                tool_result = tool_registry.execute(
                    ToolRequest(
                        tool_name="memory_search",
                        arguments={"user_id": user_id, "query": step.input.get("query", ""), "log_extra": log_extra},
                        request_id=request_id,
                        log_extra=log_extra,
                    ),
                    budget=budget,
                )

                if not tool_result.success or tool_result.result is None:
                    return [], EvidenceGapStatus.NOT_FOUND, tool_result.error

                memory_context = tool_result.result

                if not memory_context.context_text:
                    return [], EvidenceGapStatus.NOT_FOUND, None

                # A "document"-shaped record used only to carry the text
                # back through _execute_step's uniform return shape -- the
                # caller (run()) routes StepKind.MEMORY results into
                # memory_snippets, never into collected_documents.
                pseudo_document = {"text": memory_context.context_text}

                return [pseudo_document], EvidenceGapStatus.SUFFICIENT, None

            return [], EvidenceGapStatus.NOT_FOUND, None

        except Exception as error:

            logger.error("plan_step_failed", extra={**log_extra, "step_id": step.id, "error": str(error)})

            return [], EvidenceGapStatus.FAILED, str(error)
