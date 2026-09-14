"""Pure model construction/serialization tests -- no network."""

from app.ai.planning.models import (
    EvidenceGapStatus,
    Plan,
    PlanRunResult,
    PlanStep,
    PlanTerminationReason,
    StepKind,
    StepStatus,
)


def test_plan_step_defaults():
    step = PlanStep(id="step_1", purpose="Retrieve X", kind=StepKind.RETRIEVAL, tool_name="knowledge_search")

    assert step.status == StepStatus.PENDING
    assert step.gap_status is None
    assert step.depends_on == []
    assert step.input == {}


def test_plan_holds_steps_and_tracks_replans():
    plan = Plan(
        original_question="q",
        resolved_question="q",
        goal="Answer: q",
        steps=[PlanStep(id="step_1", purpose="p", kind=StepKind.RETRIEVAL, tool_name="knowledge_search")],
    )

    assert plan.replans_used == 0
    assert plan.decomposition_source == "none"
    assert len(plan.steps) == 1


def test_plan_run_result_carries_documents_and_memory_separately():
    plan = Plan(original_question="q", resolved_question="q", goal="g")

    result = PlanRunResult(
        plan=plan,
        documents=[{"document": "a.pdf", "page": 1, "text": "x"}],
        candidate_count=1,
        memory_snippets=["student is a CS major"],
        termination_reason=PlanTerminationReason.COMPLETED,
        overall_gap_status=EvidenceGapStatus.SUFFICIENT,
    )

    assert len(result.documents) == 1
    assert result.memory_snippets == ["student is a CS major"]
    # Memory must never be silently merged into documents by the model itself.
    assert all("memory" not in str(doc).lower() for doc in result.documents)


def test_enums_have_expected_values():
    assert {kind.value for kind in StepKind} == {"retrieval", "calculation", "memory", "synthesis", "verification"}
    assert {status.value for status in EvidenceGapStatus} == {
        "sufficient", "insufficient", "conflicting", "failed", "not_found",
    }
