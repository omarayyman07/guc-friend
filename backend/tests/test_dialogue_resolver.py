"""
Deterministic reference resolution -- pure, no network. Covers every
pronoun/ordinal/relational word class the brief lists, ambiguity
detection, the comparative tie-break heuristic (and its honest failure
case), and topic-transition classification.
"""

from app.ai.dialogue.models import AnswerItem, ConversationState, TrackedEntity
from app.ai.dialogue.resolver import ReferenceResolver


def _state(entities=None, items=None, topics=None, last_answer_text=None):
    return ConversationState(
        active_entities=entities or [],
        last_answer_items=items or [],
        recent_topics=topics or [],
        current_topic=(topics or [None])[-1],
        last_answer_text=last_answer_text,
        turn_count=1,
    )


def _entity(value, turn_index, mention_count=1):
    return TrackedEntity(type="course", value=value, display=value, turn_index=turn_index, mention_count=mention_count)


def _items(*texts):
    return [AnswerItem(index=i, text=t) for i, t in enumerate(texts, start=1)]


resolver = ReferenceResolver()


# ---------------------------------------------------------------------
# No pattern detected -- must not claim a match
# ---------------------------------------------------------------------

def test_no_reference_pattern_returns_unmatched():
    state = _state(entities=[_entity("MATH 301", 0)])

    result = resolver.resolve("What are the prerequisites?", state)

    assert result.matched is False


def test_empty_question_returns_unmatched():
    result = resolver.resolve("", _state())

    assert result.matched is False


# ---------------------------------------------------------------------
# Pronouns
# ---------------------------------------------------------------------

def test_singular_pronoun_resolves_to_single_entity():
    state = _state(entities=[_entity("MATH 301", 0)])

    result = resolver.resolve("What about it?", state)

    assert result.matched is True
    assert result.needs_clarification is False
    assert "MATH 301" in result.resolved_text


def test_possessive_pronoun_substitution():
    state = _state(entities=[_entity("MATH 301", 0)])

    result = resolver.resolve("What about its prerequisites?", state)

    assert "MATH 301's prerequisites" in result.resolved_text


def test_this_and_that_resolve_like_it():
    state = _state(entities=[_entity("MATH 301", 0)])

    for word in ["this", "that"]:
        result = resolver.resolve(f"Does {word} apply to me?", state)
        assert result.matched is True
        assert result.needs_clarification is False


def test_plural_pronoun_resolves_to_both_recent_entities():
    state = _state(entities=[_entity("CSEN 301", 0), _entity("MATH 301", 0)])

    result = resolver.resolve("What about their tutorial requirements?", state)

    assert result.matched is True
    assert "MATH 301" in result.resolved_text and "CSEN 301" in result.resolved_text


def test_they_them_recognized_as_plural():
    state = _state(entities=[_entity("CSEN 301", 0), _entity("MATH 301", 0)])

    for word in ["they", "them"]:
        result = resolver.resolve(f"Are {word} both offered?", state)
        assert result.matched is True
        assert result.reference_type == "pronoun"


def test_pronoun_with_no_active_entities_is_unmatched():
    result = resolver.resolve("What about it?", _state())

    assert result.matched is False


def test_pronoun_recency_disambiguates_sequential_mentions():
    """Two entities from DIFFERENT turns -- the more recent one wins, no clarification needed."""

    state = _state(entities=[_entity("CSEN 301", turn_index=2), _entity("MATH 301", turn_index=0)])

    result = resolver.resolve("What about it?", state)

    assert result.matched is True
    assert result.needs_clarification is False
    assert "CSEN 301" in result.resolved_text


def test_pronoun_genuine_tie_with_no_signal_asks_for_clarification():
    """Two entities from the SAME turn (e.g. a comparison), no comparative word anywhere -- genuine ambiguity."""

    state = _state(
        entities=[_entity("CSEN 301", turn_index=0), _entity("MATH 301", turn_index=0)],
        last_answer_text="Both courses are offered every semester.",
    )

    result = resolver.resolve("What about it?", state)

    assert result.matched is True
    assert result.needs_clarification is True
    assert "MATH 301" in result.clarification_question
    assert "CSEN 301" in result.clarification_question


def test_pronoun_tie_break_uses_comparative_word_in_previous_answer():
    """The brief's own worked example: a comparison concluded one course is stricter -- 'its' should resolve to that one."""

    state = _state(
        entities=[_entity("CSEN 301", turn_index=0), _entity("MATH 301", turn_index=0)],
        last_answer_text="MATH 301 is stricter than CSEN 301 in terms of attendance.",
    )

    result = resolver.resolve("What about its tutorial requirement?", state)

    assert result.matched is True
    assert result.needs_clarification is False
    assert "MATH 301" in result.resolved_text


def test_pronoun_prefers_the_more_frequently_mentioned_same_turn_entity():
    """
    Real bug found via live integration testing: a syllabus answer about
    MATH 301 (mentioned 4x) also mentions its prerequisites MATH 103 and
    MATH 203 (1x each) in the same turn -- pure recency ties all three,
    but "what about it?" obviously means the course actually being
    discussed, not a prerequisite named once in passing. mention_count
    (already tracked, previously unused) should resolve this without
    needing the comparative-word tie-break at all.
    """

    state = _state(
        entities=[
            _entity("MATH 301", turn_index=1, mention_count=4),
            _entity("MATH 103", turn_index=1, mention_count=1),
            _entity("MATH 203", turn_index=1, mention_count=1),
        ]
    )

    result = resolver.resolve("What about it?", state)

    assert result.matched is True
    assert result.needs_clarification is False
    assert "MATH 301" in result.resolved_text


def test_pronoun_tie_break_falls_back_to_clarification_without_a_signal():
    """Honest failure case: no comparative word anywhere -- the heuristic must not invent a winner."""

    state = _state(
        entities=[_entity("CSEN 301", turn_index=0), _entity("MATH 301", turn_index=0)],
        last_answer_text="MATH 301 meets on Mondays. CSEN 301 meets on Tuesdays.",
    )

    result = resolver.resolve("What about it?", state)

    assert result.needs_clarification is True


# ---------------------------------------------------------------------
# Ordinals
# ---------------------------------------------------------------------

def test_ordinal_second_resolves_to_list_item_two():
    state = _state(items=_items("Attend 75% of tutorials.", "Miss no more than 25%."))

    result = resolver.resolve("What about the second one?", state)

    assert result.matched is True
    assert "Miss no more than 25%" in result.resolved_text


def test_ordinal_first_third_fourth():
    items = _items("Item A", "Item B", "Item C", "Item D")

    for word, expected in [("first", "Item A"), ("third", "Item C"), ("fourth", "Item D")]:
        result = resolver.resolve(f"What about the {word} one?", _state(items=items))
        assert expected in result.resolved_text


def test_ordinal_last_resolves_to_final_item():
    state = _state(items=_items("Item A", "Item B", "Item C"))

    result = resolver.resolve("What about the last one?", state)

    assert "Item C" in result.resolved_text


def test_ordinal_with_no_answer_items_is_unmatched():
    result = resolver.resolve("What about the second one?", _state())

    assert result.matched is False


def test_ordinal_out_of_range_is_unmatched_not_guessed():
    state = _state(items=_items("Item A", "Item B"))

    result = resolver.resolve("What about the fourth one?", state)

    assert result.matched is False


def test_former_and_latter_on_two_item_list():
    state = _state(items=_items("Item A", "Item B"))

    former = resolver.resolve("Does the former apply?", state)
    latter = resolver.resolve("Does the latter apply?", state)

    assert "Item A" in former.resolved_text
    assert "Item B" in latter.resolved_text


def test_other_on_two_entities_resolves_to_the_earlier_one():
    state = _state(entities=[_entity("CSEN 301", turn_index=2), _entity("MATH 301", turn_index=0)])

    result = resolver.resolve("What about the other one?", state)

    assert "MATH 301" in result.resolved_text


# ---------------------------------------------------------------------
# Relational references
# ---------------------------------------------------------------------

def test_this_course_resolves_to_most_recent_course_entity():
    state = _state(entities=[_entity("MATH 301", turn_index=0)])

    result = resolver.resolve("What are the credit hours for this course?", state)

    assert result.matched is True
    assert "MATH 301" in result.resolved_text


def test_that_requirement_resolves_to_last_stated_item():
    state = _state(items=_items("Attend 75% of tutorials.", "Submit all assignments."))

    result = resolver.resolve("Does that requirement apply to exchange students?", state)

    assert result.matched is True
    assert "Submit all assignments" in result.resolved_text


def test_the_other_course_prefers_the_earlier_entity():
    state = _state(entities=[_entity("CSEN 301", turn_index=2), _entity("MATH 301", turn_index=0)])

    result = resolver.resolve("What about the other course?", state)

    assert "MATH 301" in result.resolved_text


def test_relational_with_no_matching_state_is_unmatched():
    result = resolver.resolve("What about this course?", _state())

    assert result.matched is False


# ---------------------------------------------------------------------
# Topic transitions
# ---------------------------------------------------------------------

def test_topic_transition_continuation_when_no_new_entity_named():
    state = _state(topics=["MATH 301"])

    result = resolver.resolve("What about the attendance policy?", state)

    assert result.topic_transition.value == "continuation"


def test_topic_transition_continuation_when_same_course_repeated():
    state = _state(topics=["MATH 301"])

    result = resolver.resolve("Tell me more about MATH 301.", state)

    assert result.topic_transition.value == "continuation"


def test_topic_transition_new_when_no_topic_history_at_all():
    result = resolver.resolve("What are the library hours?", _state())

    assert result.topic_transition.value == "new"


def test_topic_transition_related_when_a_different_topic_exists_already():
    state = _state(topics=["MATH 301"])

    result = resolver.resolve("What about CSEN 301?", state)

    assert result.topic_transition.value == "related"


def test_topic_transition_return_via_explicit_phrase():
    state = _state(topics=["MATH 301", "CSEN 301"])

    result = resolver.resolve("Back to MATH 301, what about the deadline?", state)

    assert result.topic_transition.value == "return"


def test_topic_transition_return_via_matching_older_topic():
    state = _state(topics=["MATH 301", "library"])

    result = resolver.resolve("What about MATH 301's tutorial requirement?", state)

    assert result.topic_transition.value == "return"
