"""
Plan validation (Section 20): a generated plan is executed only after
passing every check here. An invalid plan is never run -- the caller
falls back to the existing single-shot knowledge pipeline instead,
logged as `plan_rejected`. This is the one place that guarantees "only
registered tools may be called" at the plan level (ToolRegistry.execute()
is the second, independent enforcement of the same rule at the actual
call site -- defense in depth, not redundant).
"""

import json

from .models import Plan, StepKind
from ...config import PLANNER_MAX_STEPS

_REQUIRED_INPUT_KEYS = {
    "knowledge_search": "query",
    "calculator": "text",
    "memory_search": "query",
}


def _stable_signature(tool_name: str | None, input_dict: dict) -> str:

    try:
        return f"{tool_name}:{json.dumps(input_dict, sort_keys=True, default=str)}"
    except TypeError:
        return f"{tool_name}:{sorted(input_dict.items(), key=lambda pair: pair[0])}"


def _has_cycle(plan: Plan) -> bool:

    step_ids = {step.id for step in plan.steps}
    dependencies = {step.id: [dep for dep in step.depends_on if dep in step_ids] for step in plan.steps}

    WHITE, GRAY, BLACK = 0, 1, 2
    color = {step_id: WHITE for step_id in step_ids}

    def _visit(step_id: str) -> bool:

        color[step_id] = GRAY

        for dependency in dependencies.get(step_id, []):

            if color.get(dependency) == GRAY:
                return True

            if color.get(dependency) == WHITE and _visit(dependency):
                return True

        color[step_id] = BLACK

        return False

    return any(color[step_id] == WHITE and _visit(step_id) for step_id in step_ids)


class PlanValidator:

    def validate(self, plan: Plan, known_tools: set[str]) -> list[str]:
        """Returns a list of rejection reasons -- empty means valid."""

        reasons: list[str] = []

        if len(plan.steps) > PLANNER_MAX_STEPS:
            reasons.append(f"too_many_steps ({len(plan.steps)} > {PLANNER_MAX_STEPS})")

        step_ids = [step.id for step in plan.steps]

        if len(step_ids) != len(set(step_ids)):
            reasons.append("duplicate_step_ids")

        step_id_set = set(step_ids)
        seen_signatures: dict[str, str] = {}

        for step in plan.steps:

            if step.tool_name is not None and step.tool_name not in known_tools:
                reasons.append(f"unknown_tool:{step.tool_name}:{step.id}")

            for dependency in step.depends_on:
                if dependency not in step_id_set:
                    reasons.append(f"missing_dependency:{dependency}:{step.id}")

            if step.kind in (StepKind.RETRIEVAL, StepKind.CALCULATION, StepKind.MEMORY):

                required_key = _REQUIRED_INPUT_KEYS.get(step.tool_name or "")

                if required_key and not str(step.input.get(required_key, "")).strip():
                    reasons.append(f"missing_required_input:{step.id}")

            if step.tool_name is not None:

                signature = _stable_signature(step.tool_name, step.input)

                if signature in seen_signatures:
                    reasons.append(f"duplicate_step:{step.id}~{seen_signatures[signature]}")
                else:
                    seen_signatures[signature] = step.id

        if _has_cycle(plan):
            reasons.append("circular_dependency")

        return reasons
