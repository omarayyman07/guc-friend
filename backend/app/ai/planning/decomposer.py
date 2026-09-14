"""
Query decomposition (Section 3): turns a complex question into concrete
subproblems. Deterministic tier first (course-code/keyword pattern
matching -- zero LLM cost, fully offline-testable); a bounded, JSON-mode
LLM_MODEL_LIGHT fallback only when the deterministic tier can't produce
at least 2 real (RETRIEVAL/CALCULATION) steps, mirroring the exact
"deterministic first" precedent already used twice in this codebase
(intent_classifier's ambiguous-case call, Phase 9's tier-4 reference
resolution fallback).

The LLM's ONLY output channel is a bounded list of natural-language
sub-question strings -- it never names a tool, never executes anything.
Each proposed sub-question becomes one RETRIEVAL step, which still goes
through the same PlanValidator as any deterministically-produced step
before it can ever run. This is what makes an LLM-assisted decomposition
real planning infrastructure rather than "call an LLM and trust it."
"""

import json
import re

from .models import PlanStep, StepKind
from ..dialogue.state_builder import extract_course_codes
from ..tools.calculator import extract_expression, normalize_math_notation
from ...config import LLM_MODEL_LIGHT, PLANNER_MAX_STEPS
from ...observability.logging import get_logger

logger = get_logger("planner")

_CODE_FENCE_RE = re.compile(r"^```(?:json)?|```$", re.MULTILINE)

_FAILURE_KEYWORDS = ("fail", "failed", "failing")
_WITHDRAW_KEYWORDS = ("withdr",)
_CREDIT_KEYWORDS = ("credit", "graduat")
# A bounded, explainable signal that the question depends on
# user-specific context already told to the assistant (Section 11) --
# distinct from a general knowledge question. When present, the plan
# gets one MEMORY step (memory_search) alongside its retrieval steps;
# its result is kept in PlanRunResult.memory_snippets, never merged
# into document evidence (see executor.py / orchestrator.py's
# _merge_plan_memory()).
_SELF_REFERENTIAL_MARKERS = (
    "i told you", "i mentioned", "i said", "what i told", "did i tell you",
    "did i mention", "my situation", "based on what i", "you know about me",
)

_DECOMPOSITION_PROMPT = (
    "A student asked a GUC (German University in Cairo) assistant a "
    "question that may need multiple pieces of information to answer "
    "well. Break it into 2-4 concrete, standalone sub-questions that, "
    "together, would let someone answer the original question. Each "
    "sub-question must be self-contained (no pronouns referring to "
    "other sub-questions).\n\n"
    'Respond with only valid JSON: {{"sub_questions": ["...", "..."]}}\n\n'
    "Original question: {question}"
)


def _course_step(index: int, code: str, lowered_question: str) -> PlanStep:

    if any(keyword in lowered_question for keyword in _FAILURE_KEYWORDS):
        query = f"What is the policy for failing {code}?"
    elif any(keyword in lowered_question for keyword in _WITHDRAW_KEYWORDS):
        query = f"What is the withdrawal policy for {code}?"
    else:
        query = f"What are the requirements and policies for {code}?"

    return PlanStep(
        id=f"step_{index}",
        purpose=f"Retrieve information about {code}",
        kind=StepKind.RETRIEVAL,
        tool_name="knowledge_search",
        input={"query": query},
    )


def _deterministic_decompose(resolved_question: str) -> list[PlanStep]:

    lowered = resolved_question.lower()
    steps: list[PlanStep] = []

    # dict.fromkeys preserves first-seen order while dropping duplicates
    # -- the same course mentioned twice shouldn't produce two steps.
    distinct_codes = list(dict.fromkeys(extract_course_codes(resolved_question)))

    for code in distinct_codes:
        steps.append(_course_step(len(steps) + 1, code, lowered))

    if any(marker in lowered for marker in _SELF_REFERENTIAL_MARKERS):
        steps.append(
            PlanStep(
                id=f"step_{len(steps) + 1}",
                purpose="Recall relevant facts the student has told this assistant before",
                kind=StepKind.MEMORY,
                tool_name="memory_search",
                input={"query": resolved_question},
            )
        )

    if any(keyword in lowered for keyword in _CREDIT_KEYWORDS):
        steps.append(
            PlanStep(
                id=f"step_{len(steps) + 1}",
                purpose="Retrieve graduation/credit requirements",
                kind=StepKind.RETRIEVAL,
                tool_name="knowledge_search",
                input={"query": "What are the graduation credit requirements?"},
            )
        )

    normalized = normalize_math_notation(resolved_question)
    expression = extract_expression(normalized)

    if expression is not None:
        steps.append(
            PlanStep(
                id=f"step_{len(steps) + 1}",
                purpose="Calculate the numeric result",
                kind=StepKind.CALCULATION,
                tool_name="calculator",
                input={"text": resolved_question},
            )
        )

    return steps


def _llm_decompose(resolved_question: str, llm_client, max_sub_questions: int) -> list[PlanStep]:

    if llm_client is None or max_sub_questions <= 0:
        return []

    try:
        response = llm_client.chat.completions.create(
            model=LLM_MODEL_LIGHT,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You break down complex GUC student questions into "
                        "concrete sub-questions. Respond with only valid JSON."
                    ),
                },
                {"role": "user", "content": _DECOMPOSITION_PROMPT.format(question=resolved_question)},
            ],
            temperature=0,
            max_tokens=300,
            response_format={"type": "json_object"},
        )

        raw = _CODE_FENCE_RE.sub("", response.choices[0].message.content.strip()).strip()
        data = json.loads(raw)
        sub_questions = data.get("sub_questions") or []

        steps: list[PlanStep] = []

        for sub_question in sub_questions[:max_sub_questions]:

            text = str(sub_question).strip()

            if not text:
                continue

            steps.append(
                PlanStep(
                    id=f"step_{len(steps) + 1}",
                    purpose=text,
                    kind=StepKind.RETRIEVAL,
                    tool_name="knowledge_search",
                    input={"query": text},
                )
            )

        return steps

    except Exception as error:
        # Never raises -- a decomposition failure (network, quota,
        # malformed JSON) just means "no LLM-assisted steps available,"
        # same fail-safe convention as every other LLM-call site in this
        # codebase (intent_classifier, query_rewriter, memory extractor).
        logger.error("plan_decomposition_failed", extra={"error": str(error)})
        return []


def decompose(resolved_question: str, llm_client=None) -> tuple[list[PlanStep], str]:
    """
    Returns (steps, source) where source is "deterministic" | "llm" |
    "none". Steps returned here are the "real work" steps only
    (RETRIEVAL/CALCULATION) -- the caller (planner.py) appends the fixed
    SYNTHESIS + VERIFICATION closing steps, since those are structural
    and not something decomposition itself needs to decide.
    """

    deterministic_steps = _deterministic_decompose(resolved_question)
    real_step_count = sum(1 for step in deterministic_steps if step.kind in (StepKind.RETRIEVAL, StepKind.CALCULATION))

    if real_step_count >= 2:
        return deterministic_steps, "deterministic"

    llm_steps = _llm_decompose(resolved_question, llm_client, max_sub_questions=max(0, PLANNER_MAX_STEPS - 2))

    if len(llm_steps) >= 2:
        return llm_steps, "llm"

    if deterministic_steps:
        return deterministic_steps, "deterministic"

    return [], "none"
