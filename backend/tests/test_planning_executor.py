"""
Pure PlanExecutor tests using scripted fake tools (same convention
test_tool_registry.py already uses for its own timeout test) -- this
tests the executor's own bounded-execution/budget/replan logic with
controlled, deterministic tool responses, not real retrieval quality
(that's test_orchestrator_planning.py's job).
"""

from app.ai.planning.executor import PlanExecutor
from app.ai.planning.models import Plan, PlanStep, PlanTerminationReason, StepKind, StepStatus
from app.ai.tools.base import Tool
from app.ai.tools.registry import ToolCallBudget, ToolRegistry
from app.memory.models import MemoryContext


class _ScriptedKnowledgeSearch(Tool):
    name = "knowledge_search"
    description = "Scripted fake."

    def __init__(self, responses: dict | None = None, default: list | None = None):
        self.responses = responses or {}
        self.default = default if default is not None else []
        self.calls: list[str] = []

    def execute(self, **kwargs) -> dict:
        query = kwargs.get("query", "")
        self.calls.append(query)
        documents = self.responses.get(query, self.default)
        return {"success": True, "result": {"documents": documents, "candidate_count": len(documents)}, "error": None}


class _ScriptedCalculator(Tool):
    name = "calculator"
    description = "Scripted fake."

    def execute(self, **kwargs) -> dict:
        return {"success": True, "result": 42.0, "expression": "40 + 2"}


class _AlwaysFailsKnowledgeSearch(Tool):
    name = "knowledge_search"
    description = "Deterministically fails."

    def execute(self, **kwargs) -> dict:
        return {"success": False, "result": None, "error": "simulated retrieval failure"}


class _ScriptedMemorySearch(Tool):
    name = "memory_search"
    description = "Scripted fake."

    def __init__(self, text: str = "student is a Computer Engineering major"):
        self.text = text

    def execute(self, **kwargs) -> dict:
        return {"success": True, "result": MemoryContext(context_text=self.text), "error": None}


def _plan(steps, replans_used=0):
    plan = Plan(original_question="q", resolved_question="q", goal="g", steps=steps)
    plan.replans_used = replans_used
    return plan


def _step(step_id, kind, tool_name=None, query=None, text=None):
    input_dict = {}
    if query is not None:
        input_dict["query"] = query
    if text is not None:
        input_dict["text"] = text
    return PlanStep(id=step_id, purpose=step_id, kind=kind, tool_name=tool_name, input=input_dict)


def test_merges_evidence_from_multiple_steps_and_dedups():
    registry = ToolRegistry()
    registry.register(
        _ScriptedKnowledgeSearch(
            responses={
                "csen301": [{"document": "csen.pdf", "page": 1, "chunk_id": 1, "text": "csen policy", "rerank_score": 0.9}],
                "math301": [{"document": "math.pdf", "page": 1, "chunk_id": 1, "text": "math policy", "rerank_score": 0.9}],
            }
        )
    )
    registry.register(_ScriptedCalculator())

    plan = _plan([
        _step("step_1", StepKind.RETRIEVAL, "knowledge_search", query="csen301"),
        _step("step_2", StepKind.RETRIEVAL, "knowledge_search", query="math301"),
        _step("step_3", StepKind.CALCULATION, "calculator", text="40+2"),
        _step("step_4", StepKind.SYNTHESIS),
        _step("step_5", StepKind.VERIFICATION),
    ])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert result.termination_reason == PlanTerminationReason.COMPLETED
    assert len(result.documents) == 3  # 2 retrieval docs + 1 calculator doc
    assert result.tool_calls_made == 3
    assert result.retrieval_rounds == 2
    assert all(step.status == StepStatus.SUCCEEDED for step in plan.steps)


def test_memory_step_evidence_never_lands_in_documents():
    registry = ToolRegistry()
    registry.register(_ScriptedKnowledgeSearch())
    registry.register(_ScriptedMemorySearch("student failed CSEN 301 last semester"))

    plan = _plan([
        _step("step_1", StepKind.MEMORY, "memory_search", query="what did the student fail"),
        _step("step_2", StepKind.RETRIEVAL, "knowledge_search", query="graduation requirements"),
    ])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id="user-1", request_id="r1", log_extra={})

    assert result.memory_snippets == ["student failed CSEN 301 last semester"]
    assert all("memory" not in str(doc).lower() for doc in result.documents)


def test_insufficient_retrieval_triggers_exactly_one_bounded_replan_with_a_different_query():
    query = "What is the policy for failing CSEN 301?"
    broadened = "What is the policy for failing CSEN?"  # trailing "?" re-appended after dropping "301"

    registry = ToolRegistry()
    fake_tool = _ScriptedKnowledgeSearch(
        responses={
            query: [{"document": "weak.pdf", "page": 1, "chunk_id": 1, "text": "barely related", "rerank_score": 0.01}],
            broadened: [{"document": "strong.pdf", "page": 1, "chunk_id": 1, "text": "the actual policy", "rerank_score": 0.9}],
        }
    )
    registry.register(fake_tool)

    plan = _plan([_step("step_1", StepKind.RETRIEVAL, "knowledge_search", query=query)])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert plan.replans_used == 1
    assert fake_tool.calls == [query, broadened]
    assert any(document["document"] == "strong.pdf" for document in result.documents)


def test_replan_never_repeats_an_identical_query():
    """A query with no distinct broadened form (too short, no course code) must not trigger a replan at all."""

    registry = ToolRegistry()
    fake_tool = _ScriptedKnowledgeSearch(default=[])  # always NOT_FOUND
    registry.register(fake_tool)

    plan = _plan([_step("step_1", StepKind.RETRIEVAL, "knowledge_search", query="policy")])

    PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert fake_tool.calls == ["policy"]  # called exactly once, never repeated


def test_tool_call_budget_exhaustion_stops_execution_and_returns_partial_evidence(monkeypatch):
    import app.ai.planning.executor as executor_module

    monkeypatch.setattr(executor_module, "PLANNER_MAX_TOOL_CALLS", 1)

    registry = ToolRegistry()
    registry.register(
        _ScriptedKnowledgeSearch(
            responses={"a": [{"document": "a.pdf", "page": 1, "chunk_id": 1, "text": "x", "rerank_score": 0.9}]}
        )
    )

    plan = _plan([
        _step("step_1", StepKind.RETRIEVAL, "knowledge_search", query="a"),
        _step("step_2", StepKind.RETRIEVAL, "knowledge_search", query="b"),
    ])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert result.termination_reason == PlanTerminationReason.BUDGET_EXHAUSTED_TOOL_CALLS
    assert len(result.documents) == 1
    assert plan.steps[1].status == StepStatus.SKIPPED


def test_retrieval_round_budget_exhaustion(monkeypatch):
    import app.ai.planning.executor as executor_module

    monkeypatch.setattr(executor_module, "PLANNER_MAX_RETRIEVAL_ROUNDS", 1)

    registry = ToolRegistry()
    registry.register(
        _ScriptedKnowledgeSearch(
            responses={"a": [{"document": "a.pdf", "page": 1, "chunk_id": 1, "text": "x", "rerank_score": 0.9}]}
        )
    )

    plan = _plan([
        _step("step_1", StepKind.RETRIEVAL, "knowledge_search", query="a"),
        _step("step_2", StepKind.RETRIEVAL, "knowledge_search", query="b"),
    ])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert result.termination_reason == PlanTerminationReason.BUDGET_EXHAUSTED_RETRIEVAL_ROUNDS


def test_timeout_stops_execution_safely(monkeypatch):
    import app.ai.planning.executor as executor_module

    monkeypatch.setattr(executor_module, "PLANNER_TIMEOUT", -1.0)  # guaranteed already "expired"

    registry = ToolRegistry()
    registry.register(_ScriptedKnowledgeSearch())

    plan = _plan([_step("step_1", StepKind.RETRIEVAL, "knowledge_search", query="a")])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert result.termination_reason == PlanTerminationReason.TIMEOUT
    assert plan.steps[0].status == StepStatus.SKIPPED


def test_step_failure_never_raises_and_execution_continues():
    registry = ToolRegistry()
    registry.register(_AlwaysFailsKnowledgeSearch())

    plan = _plan([
        _step("step_1", StepKind.RETRIEVAL, "knowledge_search", query="a"),
        _step("step_2", StepKind.SYNTHESIS),
        _step("step_3", StepKind.VERIFICATION),
    ])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert plan.steps[0].status == StepStatus.FAILED
    assert plan.steps[1].status == StepStatus.SUCCEEDED  # execution continued
    assert result.documents == []


def test_no_evidence_at_all_is_an_honest_terminal_state():
    registry = ToolRegistry()
    registry.register(_ScriptedKnowledgeSearch(default=[]))

    plan = _plan([_step("step_1", StepKind.RETRIEVAL, "knowledge_search", query="nonexistent")])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert result.documents == []
    assert result.termination_reason == PlanTerminationReason.NO_EVIDENCE_FOUND


def test_memory_step_without_user_id_is_skipped_gracefully():
    registry = ToolRegistry()
    registry.register(_ScriptedMemorySearch())

    plan = _plan([_step("step_1", StepKind.MEMORY, "memory_search", query="anything")])

    result = PlanExecutor().run(plan, registry, ToolCallBudget(max_calls=10), user_id=None, request_id="r1", log_extra={})

    assert result.memory_snippets == []
