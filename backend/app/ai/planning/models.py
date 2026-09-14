"""
Structured plan representation (Phase 10). A Plan is an EXECUTION
STRUCTURE, not a hidden reasoning transcript -- every field here is
either consumed by PlanExecutor or logged for observability; none of it
is ever shown to the user as "here's how I thought about this" (see
app/ai/planning/planner.py and the orchestrator integration for the
user-facing boundary).

Bounded by construction: a Plan's `steps` list is capped by
PLANNER_MAX_STEPS at validation time (see validator.py) before any
step ever executes -- this module only defines the shape, not the
limits themselves.
"""

from enum import Enum

from pydantic import BaseModel, Field


class StepKind(str, Enum):

    RETRIEVAL = "retrieval"
    CALCULATION = "calculation"
    MEMORY = "memory"
    # Internal markers -- never map to a ToolRegistry call. SYNTHESIS
    # merges evidence gathered so far; VERIFICATION is a no-op placeholder
    # (real verification always happens exactly once, downstream, via
    # the existing VerificationService -- see planner.py's docstring).
    SYNTHESIS = "synthesis"
    VERIFICATION = "verification"


class StepStatus(str, Enum):

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class EvidenceGapStatus(str, Enum):
    """What a step's execution actually found, distinct from whether the
    step itself raised. A step can SUCCEED (no exception) yet find
    NOT_FOUND/INSUFFICIENT evidence."""

    SUFFICIENT = "sufficient"
    INSUFFICIENT = "insufficient"
    CONFLICTING = "conflicting"
    FAILED = "failed"
    NOT_FOUND = "not_found"


class PlanTerminationReason(str, Enum):

    COMPLETED = "completed"
    BUDGET_EXHAUSTED_STEPS = "budget_exhausted_steps"
    BUDGET_EXHAUSTED_TOOL_CALLS = "budget_exhausted_tool_calls"
    BUDGET_EXHAUSTED_RETRIEVAL_ROUNDS = "budget_exhausted_retrieval_rounds"
    BUDGET_EXHAUSTED_REPLANS = "budget_exhausted_replans"
    TIMEOUT = "timeout"
    PLAN_REJECTED_INVALID = "plan_rejected_invalid"
    NO_EVIDENCE_FOUND = "no_evidence_found"


class PlanStep(BaseModel):
    """
    One bounded unit of work. `input` carries whatever the target tool
    needs (e.g. {"query": "..."} for a RETRIEVAL step) -- deliberately
    untyped, matching ToolRequest.arguments' own convention, since
    different tools take genuinely different argument shapes.
    """

    id: str
    purpose: str
    kind: StepKind
    tool_name: str | None = None  # None for SYNTHESIS/VERIFICATION
    input: dict = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)

    status: StepStatus = StepStatus.PENDING
    gap_status: EvidenceGapStatus | None = None
    error: str | None = None
    evidence_count: int = 0


class Plan(BaseModel):
    """
    A plan is entirely request-scoped -- built, executed, and discarded
    within one process_message() call. Never persisted (mirrors Phase
    9's ConversationState design: an execution structure derived fresh
    per request is not memory).
    """

    original_question: str
    resolved_question: str
    goal: str
    steps: list[PlanStep] = Field(default_factory=list)
    replans_used: int = 0
    decomposition_source: str = "none"  # "deterministic" | "llm" | "none"


class PlanRunResult(BaseModel):
    """
    What PlanExecutor hands back to the orchestrator. `documents` is in
    the exact plain-dict shape build_context() already accepts -- the
    one deliberate seam that lets everything downstream of retrieval
    (context building, verification, citations) stay completely
    unchanged, whether the evidence came from one retrieve_documents()
    call or a multi-step plan.
    """

    plan: Plan
    documents: list[dict] = Field(default_factory=list)
    candidate_count: int = 0
    # Memory evidence is user-specific context, never GUC institutional
    # knowledge -- kept in its own field, never merged into `documents`,
    # so it can never end up in resolved_evidence/citations the way a
    # real document would (Section 11's explicit distinction). The
    # orchestrator folds this into the same memory-guidance channel
    # _retrieve_memories()/_build_memory_guidance() already use.
    memory_snippets: list[str] = Field(default_factory=list)
    termination_reason: PlanTerminationReason
    overall_gap_status: EvidenceGapStatus
    tool_calls_made: int = 0
    retrieval_rounds: int = 0
    duration_ms: int = 0
