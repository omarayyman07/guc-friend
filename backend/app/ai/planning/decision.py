"""
The planning-decision gate (Section 1 of the Phase 10 brief): a
conservative, fully deterministic check for whether a question actually
needs multi-step planning, or whether the existing single-shot
knowledge pipeline already handles it. No LLM call here at all --
measuring/keeping "unnecessary planning rate" low starts with this
function being cheap and explainable.

Fires only when the *resolved* question (already past Phase 9's
reference resolution -- so "What about the second one?" never reaches
here as a bare pronoun) names two or more distinct course-code entities
AND shows an explicit multi-clause/conditional signal. This is
deliberately narrow: a plain "Compare MATH 301 and CSEN 202" (2 course
codes, no conditional marker) does NOT trigger planning -- the existing
PIPELINE_COMPARISON guidance already handles a straightforward
side-by-side comparison adequately with one retrieval round.
"""

from ..dialogue.state_builder import extract_course_codes
from ..models import Intent, IntentResult
from ...config import PLANNER_ENABLED

_NON_PLANNABLE_PIPELINES = {"greeting", "casual", "calculation_fast"}
_NON_PLANNABLE_INTENTS = {Intent.GREETING, Intent.CASUAL_CONVERSATION}

_CONJUNCTION_MARKERS = (" and ", ",", " as well as ")

# Bounded, explainable conditional/procedural markers -- this is what
# separates "Can I graduate if I failed X and withdrew from Y?" (a real
# multi-hop question) from "Tell me about X and Y" (two topics, but no
# actual dependency between them worth planning for).
_CONDITIONAL_MARKERS = (
    "if ", "if i", "can i", "can you", "would i", "would this",
    "would that", "does it affect", "does this affect", "does that affect",
    "what happens if", "what happens when", "affect my graduation",
    "affect graduation", "still need", "still have to",
)

# A single course code combined with an explicit graduation/credit
# conditional ("does failing X affect graduation?") is still genuinely
# two-hop -- course policy, then graduation requirements -- even though
# only one course is literally named. Kept separate from the >=2-entity
# rule above rather than loosening it generally, so a plain "does X
# affect Y" with no graduation/credit topic still requires 2 real
# entities to justify planning.
_GRADUATION_MARKERS = ("graduat", "credit")


def should_plan(resolved_question: str, intent_result: IntentResult, pipeline: str) -> tuple[bool, str]:
    """
    Returns (should_plan, reason) -- the reason is for logging only,
    never shown to the user.
    """

    if not PLANNER_ENABLED:
        return False, "planner_disabled"

    if pipeline in _NON_PLANNABLE_PIPELINES:
        return False, "shortcut_pipeline"

    if intent_result is not None and intent_result.intent in _NON_PLANNABLE_INTENTS:
        # Defense in depth -- pipeline selection should already exclude
        # these, but a future pipeline-mapping change shouldn't silently
        # make planning reachable from a greeting.
        return False, "non_plannable_intent"

    if not resolved_question or not resolved_question.strip():
        return False, "empty_question"

    distinct_codes = set(extract_course_codes(resolved_question))
    lowered = resolved_question.lower()
    has_conditional = any(marker in lowered for marker in _CONDITIONAL_MARKERS)

    if len(distinct_codes) >= 2:

        has_conjunction = any(marker in lowered for marker in _CONJUNCTION_MARKERS)

        if has_conjunction and has_conditional:
            return True, "multi_entity_conditional_question"

        return False, "no_multi_clause_signal"

    if len(distinct_codes) == 1 and has_conditional and any(marker in lowered for marker in _GRADUATION_MARKERS):
        # One named course + an explicit graduation/credit conditional --
        # still genuinely two-hop (course policy, then graduation
        # requirements) even with a single named entity.
        return True, "single_entity_graduation_conditional_question"

    return False, "fewer_than_two_entities"
