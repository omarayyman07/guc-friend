"""
Planner (Section 28): the one orchestration point tying decision ->
decomposition -> validation -> execution together. Constructed once in
Orchestrator.__init__, reusing the orchestrator's already-loaded LLM
client for the decomposition fallback tier (no second client loaded).

Real verification of the plan's evidence is NOT done here -- it happens
exactly once, downstream, via the existing VerificationService /
Orchestrator._generate_with_verification() on the plan's merged
evidence, exactly like a normal single-shot retrieval would be
verified. This is what satisfies Section 21 ("reuse Phase 5
verification rather than creating a duplicate verifier"): the plan's
own VERIFICATION step is a structural placeholder recorded for
observability/plan-shape completeness, not a second verification pass.
"""

from .decision import should_plan
from .decomposer import decompose
from .executor import PlanExecutor
from .models import Plan, PlanRunResult, PlanStep, StepKind
from .validator import PlanValidator
from ..models import IntentResult
from ..tools.registry import ToolCallBudget, ToolRegistry
from ...observability.logging import get_logger

logger = get_logger("planner")


class Planner:

    def __init__(self, llm_client=None):
        self.llm_client = llm_client
        self.validator = PlanValidator()
        self.executor = PlanExecutor()

    def plan_and_execute(
        self,
        question: str,
        resolved_question: str,
        intent_result: IntentResult,
        pipeline: str,
        tool_registry: ToolRegistry,
        budget: ToolCallBudget,
        user_id: str | None,
        request_id: str | None,
        log_extra: dict,
    ) -> PlanRunResult | None:
        """
        Returns None when planning was not used at all (should_plan()
        said no, decomposition couldn't produce >=2 real steps, or
        validation rejected the plan) -- the caller then takes the
        existing single-shot retrieve_documents() path completely
        unchanged. This is the one function the orchestrator calls.
        """

        log_extra = dict(log_extra or {})

        used, reason = should_plan(resolved_question, intent_result, pipeline)

        logger.info("planning_decision", extra={**log_extra, "used": used, "reason": reason})

        if not used:
            return None

        real_steps, source = decompose(resolved_question, self.llm_client)

        if len(real_steps) < 2:
            # Not actually decomposable into a real multi-step plan --
            # honest fallback to the single-shot pipeline rather than
            # forcing a one-step "plan" that adds nothing.
            logger.info("plan_rejected", extra={**log_extra, "reasons": "insufficient_decomposition"})
            return None

        steps = list(real_steps)
        steps.append(PlanStep(id=f"step_{len(steps) + 1}", purpose="Combine gathered evidence", kind=StepKind.SYNTHESIS))
        steps.append(
            PlanStep(
                id=f"step_{len(steps) + 1}",
                purpose="Verify the combined evidence supports a conclusion",
                kind=StepKind.VERIFICATION,
            )
        )

        plan = Plan(
            original_question=question,
            resolved_question=resolved_question,
            goal=f"Answer: {resolved_question}",
            steps=steps,
            decomposition_source=source,
        )

        known_tools = {tool.name for tool in tool_registry.list_tools()}
        rejection_reasons = self.validator.validate(plan, known_tools)

        if rejection_reasons:
            logger.error("plan_rejected", extra={**log_extra, "reasons": ";".join(rejection_reasons)})
            return None

        logger.info("plan_created", extra={**log_extra, "step_count": len(plan.steps), "decomposition_source": source})

        return self.executor.run(plan, tool_registry, budget, user_id, request_id, log_extra)
