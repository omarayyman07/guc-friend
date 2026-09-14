"""
Builds ConversationState fresh from history on every request -- this is
the load-bearing design choice for Section 14's "conversation state is
NOT long-term memory" requirement: state is a pure function of the
history already flowing through the orchestrator, never written
anywhere, never read back on a later request. It cannot leak into
long-term memory by construction; Phase 3's MemoryService (persistent,
selective, user-scoped) remains the only durable-facts path and is
untouched by this package.

Entity extraction reuses the existing course-code regex
(app/rag/normalization.py) rather than duplicating it. Answer-item
parsing is a deterministic regex over the assistant's last message --
the same class of cheap heuristic Phase 8 already uses for chunk
heading detection, not a claim of perfect list parsing.
"""

import re

from .models import AnswerItem, ConversationState, TrackedEntity
from ...config import (
    DIALOGUE_MAX_ANSWER_ITEMS,
    DIALOGUE_MAX_TOPIC_HISTORY,
    DIALOGUE_MAX_TRACKED_ENTITIES,
)
from ...rag.normalization import COURSE_CODE_RE

_NUMBERED_ITEM_RE = re.compile(r"^\s*\d+[.)]\s+(.+)$", re.MULTILINE)
_BULLETED_ITEM_RE = re.compile(r"^\s*[-•*]\s+(.+)$", re.MULTILINE)

_ANSWER_TEXT_MAX_CHARS = 2000
_ITEM_TEXT_MAX_CHARS = 200


def extract_course_codes(text: str) -> list[str]:
    """Every course-code-shaped substring in `text`, canonical form ("MATH 301"), in order of appearance."""

    return [f"{match.group(1).upper()} {match.group(2)}" for match in COURSE_CODE_RE.finditer(text)]


def parse_answer_items(text: str, max_items: int = DIALOGUE_MAX_ANSWER_ITEMS) -> list[AnswerItem]:
    """
    Numbered lines ("1.", "2)") take priority over bulleted ones -- a
    literal number is a much stronger ordinal signal than a bullet.
    Index is the item's position in the parsed list, not whatever number
    literally appears in the text (robust to malformed/renumbered lists,
    and the only option at all for bulleted lists, which have no number).
    """

    if not text:
        return []

    matches = _NUMBERED_ITEM_RE.findall(text) or _BULLETED_ITEM_RE.findall(text)

    return [
        AnswerItem(index=index, text=item_text.strip()[:_ITEM_TEXT_MAX_CHARS])
        for index, item_text in enumerate(matches[:max_items], start=1)
    ]


def build_conversation_state(history: list[dict]) -> ConversationState:
    """
    The one entry point: derives everything the reference resolver and
    topic tracker need from the plain (role, content) history list the
    orchestrator already has. Bounded throughout -- active_entities and
    recent_topics are capped, last_answer_text/items are truncated.
    """

    entities_by_value: dict[str, TrackedEntity] = {}
    topic_order: list[str] = []

    for turn_index, message in enumerate(history):

        content = message.get("content") or ""

        for code in extract_course_codes(content):

            existing = entities_by_value.get(code)

            if existing is not None:
                existing.turn_index = turn_index
                existing.mention_count += 1
            else:
                entities_by_value[code] = TrackedEntity(
                    type="course", value=code, display=code, turn_index=turn_index
                )

            if code in topic_order:
                topic_order.remove(code)

            topic_order.append(code)

    active_entities = sorted(entities_by_value.values(), key=lambda entity: entity.turn_index, reverse=True)
    active_entities = active_entities[:DIALOGUE_MAX_TRACKED_ENTITIES]

    recent_topics = topic_order[-DIALOGUE_MAX_TOPIC_HISTORY:]

    last_assistant_message = next(
        (message for message in reversed(history) if message.get("role") == "assistant"),
        None,
    )

    last_answer_text = None
    last_answer_items: list[AnswerItem] = []

    if last_assistant_message is not None:

        content = last_assistant_message.get("content") or ""
        last_answer_text = content[:_ANSWER_TEXT_MAX_CHARS]
        last_answer_items = parse_answer_items(content)

    return ConversationState(
        active_entities=active_entities,
        recent_topics=recent_topics,
        current_topic=recent_topics[-1] if recent_topics else None,
        last_answer_items=last_answer_items,
        last_answer_text=last_answer_text,
        turn_count=len(history),
    )
