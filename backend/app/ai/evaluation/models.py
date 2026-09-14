"""
Structured types for the evaluation framework. Kept entirely separate
from the production request path -- nothing here is imported by
app/main.py or app/ai/orchestrator.py. Evaluation reads production
components (intent_classifier, retriever, verification service, ...);
production code never reads evaluation.
"""

from enum import Enum

from pydantic import BaseModel, Field

from ..models import Intent


class EvaluationCategory(str, Enum):

    GREETING = "greeting"
    KNOWLEDGE = "knowledge"
    CALCULATION = "calculation"
    FOLLOW_UP = "follow_up"
    COMPARISON = "comparison"
    RETRIEVAL = "retrieval"
    MEMORY = "memory"
    TOOL_SELECTION = "tool_selection"
    VERIFICATION = "verification"
    HALLUCINATION = "hallucination"
    UNSUPPORTED_QUESTION = "unsupported_question"
    EDGE_CASE = "edge_case"
    REGRESSION = "regression"
    # Phase 8: hybrid/knowledge-engine categories.
    EXACT_MATCH = "exact_match"
    LEXICAL = "lexical"
    METADATA_FILTER = "metadata_filter"
    HYBRID = "hybrid"
    MULTI_DOCUMENT = "multi_document"
    TEMPORAL = "temporal"
    CONTRADICTION = "contradiction"
    CROSS_DOMAIN = "cross_domain"
    # Phase 9: conversation intelligence (deterministic reference
    # resolution -- see app/ai/dialogue/). Offline/LLM-free by
    # construction: exercises build_conversation_state() + ReferenceResolver
    # directly, never the LLM QueryRewriter fallback tier.
    CONVERSATION = "conversation"
    # Phase 10: bounded planning (see app/ai/planning/). Offline/LLM-free
    # for the deterministic-decomposition cases -- exercises should_plan()
    # + decompose() + PlanValidator directly, never the real orchestrator
    # or Groq; cases specifically probing the LLM decomposition fallback
    # are marked requires_llm=True, run only under --live.
    PLANNING = "planning"
    # Phase 11: advanced memory (see app/memory/{ranking,lifecycle,
    # conflict,policy}.py). Offline/LLM-free -- exercises the real
    # MemoryRetriever + a temp MemoryDatabase + the real embedding
    # model directly, same mechanism the original Phase 6 MEMORY
    # category already used, extended with richer per-memory seeding
    # (type/confidence/source, not just plain text).
    MEMORY_ADVANCED = "memory_advanced"
    # Phase 12: cross-cutting adversarial cases -- a hostile input paired
    # with a normal, safe expectation. Each case reuses an existing
    # evaluator (routing/planning/memory_advanced/conversation) via the
    # expected_* fields it sets; there is no separate adversarial
    # evaluator. See metrics.adversarial_metrics().
    ADVERSARIAL = "adversarial"


class EvaluationCase(BaseModel):
    """
    One labeled test case. Not every field applies to every category --
    each category's evaluator (see runner.py) only reads the fields
    relevant to it; the rest stay at their defaults. Deliberately one
    flat model rather than a discriminated union per category, per the
    project's own "don't require every field for every case" guidance.
    """

    id: str
    category: EvaluationCategory
    question: str
    history: list[dict] = Field(default_factory=list)
    notes: str | None = None
    difficulty: str | None = None
    # True => needs a real LLM call somewhere (context resolution or
    # full generation) -- skipped in the default offline run, only
    # evaluated under --live.
    requires_llm: bool = False

    # -- Intent / routing --
    expected_intent: Intent | None = None
    expected_pipeline: str | None = None
    # e.g. ["knowledge_search"], ["calculator"], [] means "no tool expected".
    expected_tools: list[str] = Field(default_factory=list)

    # -- Retrieval -- substrings expected among the top-K retrieved document names.
    expected_evidence_documents: list[str] = Field(default_factory=list)
    # When True, every name in expected_evidence_documents must appear
    # (multi-document retrieval) instead of the default "any one of them".
    require_all_evidence_documents: bool = False

    # -- Contradiction / temporal (Phase 8) -- evidence_documents below
    # (already used by verification cases) doubles as the hand-built
    # evidence pair; no separate fixture-ingestion machinery needed since
    # context_manager.resolve_conflicts()/Reranker.rerank() both operate
    # on plain evidence dicts already.
    expected_conflict_resolution: str | None = None  # "a" | "b" | "unresolved"
    expected_current_document: str | None = None  # substring expected to rank first after reranking

    # -- Calculation --
    expected_calculation_result: float | None = None

    # -- Memory --
    seed_memories: list[str] = Field(default_factory=list)
    expected_memory_retrieved: bool | None = None
    expected_memory_substring: str | None = None

    # -- Verification -- a hand-built scenario, no LLM needed to exercise it.
    candidate_answer: str | None = None
    evidence_documents: list[dict] = Field(default_factory=list)
    memory_text: str | None = None
    expected_verification_action: str | None = None  # "PASS" | "REVISE" | "FALLBACK"
    expected_hallucination: bool | None = None

    # -- Context resolution / end-to-end (live-only) --
    expected_is_follow_up: bool | None = None
    expected_answer_contains: list[str] = Field(default_factory=list)

    # -- Conversation intelligence (Phase 9) -- offline, deterministic:
    # exercises build_conversation_state()/ReferenceResolver directly
    # against `history`/`question` above (history already exists from
    # Phase 6, reused as-is for multi-turn cases).
    expected_resolved_question_contains: list[str] = Field(default_factory=list)
    expected_needs_clarification: bool | None = None
    expected_topic_transition: str | None = None  # "continuation" | "related" | "new" | "return"

    # -- Bounded planning (Phase 10) -- offline against should_plan()/
    # decompose()/PlanValidator directly (history/question already exist
    # above; a case sets resolved_question via `question` -- the
    # deterministic evaluator treats `question` as already-resolved,
    # matching how the real orchestrator calls this stage after Phase 9).
    expected_planner_used: bool | None = None
    expected_min_steps: int | None = None
    expected_plan_valid: bool | None = None

    # -- Advanced memory (Phase 11) -- richer seeding than the original
    # seed_memories (plain text): each dict may set memory/category/
    # importance/confidence/source/created_days_ago (an integer, so a
    # case can seed a deliberately "old" memory for recency-decay
    # tests, converted to a real created_at timestamp by the evaluator).
    # Kept separate from seed_memories (Phase 6, reused as-is for the
    # original simple MEMORY-category cases) rather than replacing it.
    seed_memory_records: list[dict] = Field(default_factory=list)
    # Deliberately NOT named expected_memory_retrieved -- that field name
    # is the (unrelated) Phase 3/6 _evaluate_memory() evaluator's own
    # dispatch condition, keyed off seed_memories (plain text list), not
    # seed_memory_records. Reusing it here would silently double-dispatch
    # both evaluators for the same case.
    expected_memory_advanced_retrieved: bool | None = None
    expected_memory_count: int | None = None
    expected_top_memory_substring: str | None = None


class ExternalFailure(BaseModel):
    """
    A case that could not be evaluated because of an environment/
    provider problem (Groq quota, timeout, network) -- never counted
    toward AI-quality metrics (Step 12's central requirement).
    """

    case_id: str
    reason: str


class EvaluationResult(BaseModel):

    case_id: str
    category: EvaluationCategory
    passed: bool
    expected: dict = Field(default_factory=dict)
    actual: dict = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)
    latency_ms: float | None = None
    llm_calls: int | None = None
    # None means "not measured" -- never a fabricated 0.
    input_tokens: int | None = None
    output_tokens: int | None = None
    request_id: str | None = None
    details: str | None = None


class LLMUsageSummary(BaseModel):
    """
    Token usage is honestly reported as unavailable rather than
    estimated: LLMProvider.generate_answer() discards response.usage
    today, and Phase 6 deliberately doesn't modify LLMProvider to add
    capture. Call counts, by contrast, are real -- recovered from
    existing log events during a live run.
    """

    calls_recorded_for: int = 0
    total_calls: int | None = None
    total_input_tokens: int | None = None
    total_output_tokens: int | None = None
    tokens_available: bool = False
    note: str = "Token usage is not captured by LLMProvider; call counts are recovered from log events."


class EvaluationSummary(BaseModel):

    dataset_version: str
    timestamp: str
    mode: str  # "offline" | "live"
    total_cases: int
    evaluated_cases: int
    skipped_cases: int
    passed: int
    failed: int
    pass_rate: float | None = None
    category_metrics: dict[str, dict] = Field(default_factory=dict)
    intent_metrics: dict = Field(default_factory=dict)
    retrieval_metrics: dict = Field(default_factory=dict)
    verification_metrics: dict = Field(default_factory=dict)
    tool_metrics: dict = Field(default_factory=dict)
    memory_metrics: dict = Field(default_factory=dict)
    knowledge_metrics: dict = Field(default_factory=dict)
    conversation_metrics: dict = Field(default_factory=dict)
    planning_metrics: dict = Field(default_factory=dict)
    memory_advanced_metrics: dict = Field(default_factory=dict)
    adversarial_metrics: dict = Field(default_factory=dict)
    latency_metrics: dict = Field(default_factory=dict)
    llm_usage: LLMUsageSummary = Field(default_factory=LLMUsageSummary)
    external_failures: list[ExternalFailure] = Field(default_factory=list)
    failures: list[EvaluationResult] = Field(default_factory=list)
    threshold_violations: list[str] = Field(default_factory=list)
