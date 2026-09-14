"""
ConversationState building -- pure, deterministic, no network. State is
derived fresh from a plain history list every time (never persisted),
which is what this test suite exercises directly.
"""

from app.ai.dialogue.state_builder import build_conversation_state, extract_course_codes, parse_answer_items


def _msg(role, content):
    return {"role": role, "content": content}


def test_extract_course_codes_handles_formatting_variants():
    assert extract_course_codes("MATH301") == ["MATH 301"]
    assert extract_course_codes("MATH 301") == ["MATH 301"]
    assert extract_course_codes("MATH-301") == ["MATH 301"]


def test_extract_course_codes_finds_multiple():
    assert extract_course_codes("Compare MATH 301 and CSEN 301") == ["MATH 301", "CSEN 301"]


def test_extract_course_codes_empty_for_no_codes():
    assert extract_course_codes("what time does the library close?") == []


def test_parse_answer_items_numbered_list():
    text = "There are two requirements:\n1. Attend 75% of tutorials.\n2. Miss no more than 25%."

    items = parse_answer_items(text)

    assert len(items) == 2
    assert items[0].index == 1
    assert "75%" in items[0].text
    assert items[1].index == 2
    assert "25%" in items[1].text


def test_parse_answer_items_bulleted_list_when_no_numbers():
    text = "Requirements:\n- Attend tutorials\n- Submit assignments"

    items = parse_answer_items(text)

    assert len(items) == 2
    assert items[0].text == "Attend tutorials"


def test_parse_answer_items_prefers_numbered_over_bulleted():
    text = "1. First item\n- some unrelated bullet\n2. Second item"

    items = parse_answer_items(text)

    assert len(items) == 2
    assert items[0].text == "First item"


def test_parse_answer_items_empty_for_plain_prose():
    assert parse_answer_items("This is just a normal sentence with no list.") == []


def test_parse_answer_items_bounded():
    text = "\n".join(f"{i}. item {i}" for i in range(1, 30))

    items = parse_answer_items(text, max_items=10)

    assert len(items) == 10


def test_build_conversation_state_empty_history():
    state = build_conversation_state([])

    assert state.active_entities == []
    assert state.current_topic is None
    assert state.last_answer_items == []
    assert state.turn_count == 0


def test_build_conversation_state_tracks_course_entity():
    history = [
        _msg("user", "Tell me about MATH 301."),
        _msg("assistant", "MATH 301 covers calculus."),
    ]

    state = build_conversation_state(history)

    assert len(state.active_entities) == 1
    assert state.active_entities[0].value == "MATH 301"
    assert state.current_topic == "MATH 301"


def test_build_conversation_state_most_recent_entity_first():
    history = [
        _msg("user", "Tell me about MATH 301."),
        _msg("assistant", "MATH 301 is a calculus course."),
        _msg("user", "What about CSEN 301?"),
        _msg("assistant", "CSEN 301 is a systems course."),
    ]

    state = build_conversation_state(history)

    assert state.active_entities[0].value == "CSEN 301"
    assert state.current_topic == "CSEN 301"


def test_build_conversation_state_recent_topics_bounded_and_ordered():
    history = []
    for code in ["MATH 301", "CSEN 301", "PHYS 301", "BIOL 301", "CHEM 301", "ARCH 301"]:
        history.append(_msg("user", f"Tell me about {code}."))
        history.append(_msg("assistant", f"{code} details."))

    state = build_conversation_state(history)

    assert len(state.recent_topics) <= 5
    assert state.recent_topics[-1] == "ARCH 301"


def test_build_conversation_state_repeated_mention_updates_recency_not_duplicated():
    history = [
        _msg("user", "Tell me about MATH 301."),
        _msg("assistant", "MATH 301 covers calculus."),
        _msg("user", "What about CSEN 301?"),
        _msg("assistant", "CSEN 301 covers systems."),
        _msg("user", "Back to MATH 301, what are the prerequisites?"),
    ]

    state = build_conversation_state(history)

    values = [entity.value for entity in state.active_entities]
    assert values.count("MATH 301") == 1
    assert state.active_entities[0].value == "MATH 301"
    # "MATH 301" is said 3 times total: the user's first mention, the
    # assistant's echo of it, and the user's "Back to MATH 301" -- both
    # roles are scanned, so this is the correct count, not 2.
    assert state.active_entities[0].mention_count == 3


def test_build_conversation_state_captures_last_answer_items():
    history = [
        _msg("user", "What are the attendance requirements for MATH 301?"),
        _msg("assistant", "There are two requirements:\n1. Attend 75%.\n2. Miss no more than 25%."),
    ]

    state = build_conversation_state(history)

    assert len(state.last_answer_items) == 2
    assert state.last_answer_text is not None


def test_build_conversation_state_only_uses_the_most_recent_assistant_message():
    history = [
        _msg("user", "q1"),
        _msg("assistant", "1. old item one\n2. old item two"),
        _msg("user", "q2"),
        _msg("assistant", "just a plain sentence, no list"),
    ]

    state = build_conversation_state(history)

    assert state.last_answer_items == []
    assert "plain sentence" in state.last_answer_text
