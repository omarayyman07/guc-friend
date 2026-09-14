"""
Decides whether one conversation turn contains a durable, useful fact
worth remembering, and -- in a single LLM call -- whether it's brand
new, a restatement of an existing memory (dedup), or a contradiction of
one (conflict resolution). A cheap deterministic pre-filter keeps the
common case (greetings, casual chat, calculations, ordinary questions
with no self-referential language) free of any LLM call.

A failure anywhere in here must never surface to the caller as an
exception -- memory extraction is always optional relative to
answering the user's question.
"""

import json
import re

from . import conflict as conflict_module
from . import policy
from .models import ExtractionResult, MemoryDecision, MemoryImportance, MemoryType
from ..ai.models import Intent
from ..config import LLM_MODEL_LIGHT, MEMORY_DEDUP_SIMILARITY
from ..observability.logging import get_logger

logger = get_logger("memory")

_CODE_FENCE_RE = re.compile(r"^```(?:json)?|```$", re.MULTILINE)

# Reuses Phase 2's already-computed intent -- these categories are
# reliably never a source of a durable personal fact, so extraction
# never even runs the self-referential check for them.
_SKIPPED_INTENTS = {Intent.GREETING, Intent.CASUAL_CONVERSATION, Intent.CALCULATION}

_SELF_REFERENTIAL_PHRASES = (
    "i'm", "i am", "i've", "i have", "my ", "i take", "i took", "i dropped",
    "i prefer", "i study", "i major", "i'll be", "i will be", "i plan to",
    "i want to", "i need to", "i'm a", "i am a",
)

_EXTRACTION_PROMPT = """You extract durable, useful facts about a student from one conversation turn, for a university assistant's long-term memory. Be selective -- most turns contain nothing worth remembering.

Only extract a fact if the student stated something about THEMSELVES that would be useful in a LATER, unrelated conversation (e.g. their major, academic year, department, a course they are taking or dropped, a stable preference, an ongoing goal). Do NOT extract:
- the question itself
- general facts about GUC policies/courses (not about the student)
- vague or uncertain statements ("I think maybe...")
- one-off details unlikely to matter again

Pick the MOST SPECIFIC applicable memory type:
- "preference": a stated preference for how answers/work should be done (response style, language, format).
- "goal": something the student is working toward or trying to accomplish. If it is, also set "goal_status" to "active" (still in progress), "completed" (just finished), or "abandoned" (student says they stopped).
- "profile": stable identity/context facts (major, year, department).
- "temporary": explicitly scoped to only this conversation or a short current task ("for this conversation, use Java").
- "episodic": a specific one-time event or decision worth remembering, not fitting the above.
- "semantic": any other stable, general fact about the student not covered above.

{existing_memory_section}
STUDENT MESSAGE:
{question}

ASSISTANT'S ANSWER (context only, do not extract facts from this):
{answer}

Respond with ONLY a JSON object in exactly this shape, no other text:
{{"decision": "NO_MEMORY" | "STORE_NEW" | "UPDATE_EXISTING" | "SUPERSEDE_EXISTING", "memory": "<concise third-person fact, or null>", "category": "preference" | "goal" | "profile" | "temporary" | "episodic" | "semantic" | null, "goal_status": "active" | "completed" | "abandoned" | null, "importance": "HIGH" | "MEDIUM" | "LOW" | null, "confidence": <number between 0 and 1>}}

Rules for "decision":
- NO_MEMORY: nothing worth remembering in this message.
- STORE_NEW: a new, useful fact, unrelated to the existing memory below (if any).
- UPDATE_EXISTING: this message restates the SAME fact as the existing memory below (same meaning, maybe reworded) -- "memory" should be the best current phrasing.
- SUPERSEDE_EXISTING: this message CONTRADICTS or REPLACES the existing memory below (e.g. dropped a course they were previously taking) -- "memory" should be the new, current fact.
"""


def _looks_self_referential(question: str) -> bool:

    normalized = question.lower()

    return any(phrase in normalized for phrase in _SELF_REFERENTIAL_PHRASES)


class MemoryExtractor:

    def __init__(self, llm_client, retriever):
        self._client = llm_client
        self._retriever = retriever

    def should_consider(self, question: str, intent: Intent) -> bool:
        """Deterministic pre-filter -- true only for messages plausibly worth an extraction call."""

        if intent in _SKIPPED_INTENTS:
            return False

        return _looks_self_referential(question)

    def extract(self, user_id: str, question: str, answer: str) -> tuple[ExtractionResult, dict | None]:
        """
        Returns (result, matched_existing_memory_row_or_None). Never
        raises -- any failure (network, parsing, malformed model
        output) becomes a NO_MEMORY result, logged but not propagated.
        """

        try:
            candidates = self._retriever.find_similar(
                user_id, question, min_similarity=MEMORY_DEDUP_SIMILARITY
            )
            existing = candidates[0][0] if candidates else None

            existing_section = (
                f"EXISTING RELATED MEMORY:\n{existing['memory']}\n\n" if existing else ""
            )

            prompt = _EXTRACTION_PROMPT.format(
                existing_memory_section=existing_section,
                question=question,
                answer=(answer or "")[:500],
            )

            response = self._client.chat.completions.create(
                model=LLM_MODEL_LIGHT,
                messages=[
                    {
                        "role": "system",
                        "content": "You extract durable facts for a memory system. Respond with only valid JSON.",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0,
                max_tokens=400,
                response_format={"type": "json_object"},
            )

            raw = _CODE_FENCE_RE.sub("", response.choices[0].message.content.strip()).strip()
            data = json.loads(raw)

            decision_value = str(data.get("decision", "NO_MEMORY")).upper().strip()

            if decision_value not in MemoryDecision.__members__:
                decision_value = "NO_MEMORY"

            decision = MemoryDecision(decision_value)

            if decision == MemoryDecision.NO_MEMORY:
                return ExtractionResult(decision=decision), existing

            memory_text = str(data.get("memory") or "").strip()

            if not memory_text:
                return ExtractionResult(decision=MemoryDecision.NO_MEMORY), existing

            category_value = str(data.get("category") or "episodic").lower().strip()

            try:
                category = MemoryType(category_value)
            except ValueError:
                category = MemoryType.EPISODIC

            importance_value = str(data.get("importance") or "MEDIUM").upper().strip()

            try:
                importance = MemoryImportance(importance_value)
            except ValueError:
                importance = MemoryImportance.MEDIUM

            llm_confidence = max(0.0, min(1.0, float(data.get("confidence", 0.5))))

            # Source is computed deterministically from the RAW question
            # text, never asked of the LLM (Section 8/9) -- and the
            # confidence floor/ceiling it implies is applied on top of
            # whatever the model itself reported, not instead of it.
            source = policy.classify_source(question)
            confidence = policy.confidence_floor_for_source(source, llm_confidence)

            structured_value = None

            if category == MemoryType.GOAL:

                goal_status = str(data.get("goal_status") or "active").lower().strip()

                if goal_status not in ("active", "completed", "abandoned"):
                    goal_status = "active"

                structured_value = {"status": goal_status}

            target_memory_id = None

            if decision in (MemoryDecision.UPDATE_EXISTING, MemoryDecision.SUPERSEDE_EXISTING):

                if existing is None:
                    # Model claimed a dedup/conflict but we have no
                    # candidate to apply it to -- fall back to storing
                    # as new rather than losing the fact entirely.
                    decision = MemoryDecision.STORE_NEW
                else:
                    target_memory_id = existing["id"]

            result = ExtractionResult(
                decision=decision,
                memory=memory_text,
                category=category,
                importance=importance,
                confidence=confidence,
                source=source,
                structured_value=structured_value,
                target_memory_id=target_memory_id,
            )

            # Deterministic precedence overlay (Sections 11/17) -- a
            # weakly-inferred statement must never silently supersede an
            # explicit memory, regardless of what the LLM itself decided.
            result = conflict_module.resolve(existing, result)

            return result, existing

        except Exception as error:
            logger.error("memory_extraction_failed", extra={"error": str(error)})
            return ExtractionResult(decision=MemoryDecision.NO_MEMORY), None
