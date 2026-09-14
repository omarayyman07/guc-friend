"""Pure PlanValidator tests -- no network. Covers every invalid-plan category from Section 20."""

from app.ai.planning.models import Plan, PlanStep, StepKind
from app.ai.planning.validator import PlanValidator

validator = PlanValidator()
_KNOWN_TOOLS = {"knowledge_search", "calculator", "memory_search"}


def _plan(steps):
    return Plan(original_question="q", resolved_question="q", goal="g", steps=steps)


def test_valid_plan_has_no_rejection_reasons():
    plan = _plan([
        PlanStep(id="step_1", purpose="p1", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "a"}),
        PlanStep(id="step_2", purpose="p2", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "b"}),
        PlanStep(id="step_3", purpose="synthesis", kind=StepKind.SYNTHESIS),
    ])

    assert validator.validate(plan, _KNOWN_TOOLS) == []


def test_too_many_steps_rejected(monkeypatch):
    import app.ai.planning.validator as validator_module

    monkeypatch.setattr(validator_module, "PLANNER_MAX_STEPS", 2)

    plan = _plan([
        PlanStep(id="step_1", purpose="p1", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "a"}),
        PlanStep(id="step_2", purpose="p2", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "b"}),
        PlanStep(id="step_3", purpose="p3", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "c"}),
    ])

    reasons = validator.validate(plan, _KNOWN_TOOLS)

    assert any(reason.startswith("too_many_steps") for reason in reasons)


def test_unknown_tool_rejected():
    plan = _plan([PlanStep(id="step_1", purpose="p", kind=StepKind.RETRIEVAL, tool_name="shell_exec", input={"query": "a"})])

    reasons = validator.validate(plan, _KNOWN_TOOLS)

    assert any(reason.startswith("unknown_tool") for reason in reasons)


def test_missing_dependency_rejected():
    plan = _plan([
        PlanStep(id="step_1", purpose="p", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "a"}, depends_on=["step_99"]),
    ])

    reasons = validator.validate(plan, _KNOWN_TOOLS)

    assert any(reason.startswith("missing_dependency") for reason in reasons)


def test_circular_dependency_rejected():
    plan = _plan([
        PlanStep(id="step_1", purpose="p1", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "a"}, depends_on=["step_2"]),
        PlanStep(id="step_2", purpose="p2", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "b"}, depends_on=["step_1"]),
    ])

    reasons = validator.validate(plan, _KNOWN_TOOLS)

    assert "circular_dependency" in reasons


def test_duplicate_step_rejected():
    plan = _plan([
        PlanStep(id="step_1", purpose="p1", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "same"}),
        PlanStep(id="step_2", purpose="p2", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "same"}),
    ])

    reasons = validator.validate(plan, _KNOWN_TOOLS)

    assert any(reason.startswith("duplicate_step") for reason in reasons)


def test_missing_required_input_rejected():
    plan = _plan([PlanStep(id="step_1", purpose="p", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={})])

    reasons = validator.validate(plan, _KNOWN_TOOLS)

    assert any(reason.startswith("missing_required_input") for reason in reasons)


def test_synthesis_and_verification_steps_never_need_input_or_a_tool():
    plan = _plan([
        PlanStep(id="step_1", purpose="p1", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "a"}),
        PlanStep(id="step_2", purpose="combine", kind=StepKind.SYNTHESIS),
        PlanStep(id="step_3", purpose="verify", kind=StepKind.VERIFICATION),
    ])

    assert validator.validate(plan, _KNOWN_TOOLS) == []


def test_duplicate_step_ids_rejected():
    plan = _plan([
        PlanStep(id="step_1", purpose="p1", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "a"}),
        PlanStep(id="step_1", purpose="p2", kind=StepKind.RETRIEVAL, tool_name="knowledge_search", input={"query": "b"}),
    ])

    reasons = validator.validate(plan, _KNOWN_TOOLS)

    assert "duplicate_step_ids" in reasons
