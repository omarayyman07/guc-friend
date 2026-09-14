"""
Turns ConversationState into a small, bounded guidance block for
generation -- reuses the existing `_build_extra_instructions()`
injection point (the same seam Phase 3's memory_guidance and Phase 8's
comparison pipeline_guidance already use) rather than a second
prompt-assembly path. This is Section 15's "context selection": recent
messages/summary/memory/evidence are already selected elsewhere
unchanged; this adds only the new, bounded dialogue-state slice.
"""

from .models import ConversationState

DIALOGUE_GUIDANCE_HEADER = (
    "CONVERSATION CONTEXT (helps you understand references like \"it\" or "
    "\"the second one\" in the student's question -- do not repeat this "
    "section back to the student):"
)

_MAX_ENTITIES_SHOWN = 5
_MAX_ITEMS_SHOWN = 5
_ITEM_PREVIEW_CHARS = 80


def select_dialogue_guidance(state: ConversationState) -> str | None:

    if not state.active_entities and not state.last_answer_items and not state.current_topic:
        return None

    lines = []

    if state.current_topic:
        lines.append(f"- Current topic: {state.current_topic}")

    if state.active_entities:
        names = ", ".join(entity.display for entity in state.active_entities[:_MAX_ENTITIES_SHOWN])
        lines.append(f"- Recently discussed: {names}")

    if state.last_answer_items:
        items_text = "; ".join(
            f"{item.index}. {item.text[:_ITEM_PREVIEW_CHARS]}"
            for item in state.last_answer_items[:_MAX_ITEMS_SHOWN]
        )
        lines.append(f"- Your previous answer listed: {items_text}")

    if not lines:
        return None

    return f"{DIALOGUE_GUIDANCE_HEADER}\n" + "\n".join(lines)
