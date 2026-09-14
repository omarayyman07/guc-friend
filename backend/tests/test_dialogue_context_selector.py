"""
Bounded dialogue-guidance text generation -- pure, no network.
"""

from app.ai.dialogue.context_selector import select_dialogue_guidance
from app.ai.dialogue.models import AnswerItem, ConversationState, TrackedEntity


def test_empty_state_produces_no_guidance():
    assert select_dialogue_guidance(ConversationState()) is None


def test_guidance_includes_current_topic():
    state = ConversationState(current_topic="MATH 301")

    guidance = select_dialogue_guidance(state)

    assert guidance is not None
    assert "MATH 301" in guidance


def test_guidance_includes_active_entities():
    state = ConversationState(
        active_entities=[TrackedEntity(type="course", value="MATH 301", display="MATH 301", turn_index=0)]
    )

    guidance = select_dialogue_guidance(state)

    assert "MATH 301" in guidance


def test_guidance_includes_last_answer_items():
    state = ConversationState(
        last_answer_items=[
            AnswerItem(index=1, text="Attend 75% of tutorials."),
            AnswerItem(index=2, text="Miss no more than 25%."),
        ]
    )

    guidance = select_dialogue_guidance(state)

    assert "Attend 75%" in guidance
    assert "1." in guidance and "2." in guidance


def test_guidance_never_reveals_more_than_bounded_number_of_entities():
    entities = [
        TrackedEntity(type="course", value=f"C{i}", display=f"C{i}", turn_index=i)
        for i in range(10)
    ]
    state = ConversationState(active_entities=entities)

    guidance = select_dialogue_guidance(state)

    # Bounded to 5 shown -- not all 10.
    assert "C4" in guidance
    assert "C5" not in guidance
    assert "C9" not in guidance
