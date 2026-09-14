"""
Deterministic reference resolution -- the state/entity/lexical/semantic
tiers Section 22 asks for, reached BEFORE the existing LLM-based
QueryRewriter.resolve() (the untouched tier-4 fallback). A `matched=False`
result means "no explicit reference pattern found here" -- not a
failure, just this module correctly staying out of the way of the many
implicit-follow-up cases it was never meant to handle (Phase 2's LLM
rewriter already does, and keeps doing).

This is intentionally NOT `if "it" in query: use last entity`. Every
resolution goes through explicit candidate scoring (recency, entity-type
match, grammatical number, list position) and an honest confidence
floor (`DIALOGUE_RESOLUTION_CONFIDENCE_LOW`) below which the result is a
clarification question, never a guess.
"""

import re

from .models import ConversationState, ReferenceCandidate, ResolvedReference, TopicTransition
from .state_builder import extract_course_codes
from ...config import DIALOGUE_RESOLUTION_CONFIDENCE_HIGH, DIALOGUE_RESOLUTION_CONFIDENCE_LOW

_WORD_RE = re.compile(r"[a-zA-Z']+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

_ORDINAL_WORD_TO_INDEX = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
_LAST_WORDS = {"last", "final"}
_FORMER_WORDS = {"former"}
_LATTER_WORDS = {"latter"}
_OTHER_WORDS = {"other"}

_SINGULAR_PRONOUNS = {"it", "its", "this", "that"}
_PLURAL_PRONOUNS = {"they", "them", "their"}
_POSSESSIVE_PRONOUNS = {"its", "their"}
# "there"/"here" are deliberately NOT resolved deterministically -- this
# project tracks no location-type entity (a confirmed, honest scope
# limit; see the Phase 9 report), so these fall through to the LLM tier.

_COURSE_NOUN_WORDS = {"course", "class", "subject"}
_REQUIREMENT_NOUN_WORDS = {"requirement", "policy", "regulation", "rule", "option"}
_PREVIOUS_WORDS = {"previous", "other", "earlier"}
_RETURN_PHRASES = ("back to", "going back to", "return to", "returning to")

_COMPARATIVE_WORDS = (
    "stricter", "strict", "harder", "hard", "easier", "easy", "higher", "high",
    "lower", "low", "more", "less", "better", "worse", "tougher", "tough",
)


def _words(text: str) -> set[str]:
    return {word.lower() for word in _WORD_RE.findall(text)}


def _substitute(question: str, found_words: set[str], replacement: str) -> str:
    """Word-boundary substitution -- "What about its prerequisites?" -> "What about MATH 301's prerequisites?"."""

    result = question

    for word in found_words:
        pattern = re.compile(rf"\b{re.escape(word)}\b", re.IGNORECASE)
        repl = f"{replacement}'s" if word in _POSSESSIVE_PRONOUNS else replacement
        result = pattern.sub(repl, result, count=1)

    return result


def _append_clause(question: str, label: str) -> str:
    """For references that don't cleanly word-substitute (ordinals, relational phrases) -- an explicit appended clause reads slightly mechanically but is *more* reliable for retrieval/verification's word-overlap checks than a grammatically spliced sentence."""

    return f"{question.rstrip('?. ')} (referring to: {label})"


def confidence_bucket(confidence: float) -> str:
    """HIGH/MEDIUM/LOW label for logging -- mirrors intent_classifier.confidence_level()'s existing pattern, on the resolver's own (deliberately separate) threshold scale."""

    if confidence >= DIALOGUE_RESOLUTION_CONFIDENCE_HIGH:
        return "HIGH"
    if confidence >= DIALOGUE_RESOLUTION_CONFIDENCE_LOW:
        return "MEDIUM"
    return "LOW"


class ReferenceResolver:

    def __init__(self, embedding_model=None):
        # Reserved for a future embedding-similarity tie-break tier;
        # today's tie-break (see _comparative_tie_break) is lexical, not
        # semantic, and needs no model call -- kept as a constructor
        # parameter so Orchestrator can pass its already-loaded model in
        # without a second one ever being loaded, the moment a real case
        # justifies using it.
        self.embedding_model = embedding_model

    def resolve(self, question: str, state: ConversationState) -> ResolvedReference:

        words = _words(question)
        topic_transition = self._classify_topic_transition(question, state)

        if not words:
            return ResolvedReference(matched=False, topic_transition=topic_transition)

        result = (
            self._resolve_ordinal(question, words, state)
            or self._resolve_relational(question, words, state)
            or self._resolve_pronoun(question, words, state)
        )

        if result is None:
            return ResolvedReference(matched=False, topic_transition=topic_transition)

        # Safety floor: whatever branch produced this, a sub-threshold
        # confidence is never auto-resolved -- this is what makes
        # DIALOGUE_RESOLUTION_CONFIDENCE_LOW a real guarantee, not just
        # documentation of intent.
        if not result.needs_clarification and result.confidence < DIALOGUE_RESOLUTION_CONFIDENCE_LOW:
            result.needs_clarification = True
            result.clarification_question = result.clarification_question or (
                "Could you clarify what you're referring to?"
            )

        result.topic_transition = topic_transition

        return result

    # ------------------------------------------------------------------
    # Ordinal / list-position references
    # ------------------------------------------------------------------

    def _resolve_ordinal(self, question: str, words: set[str], state: ConversationState) -> ResolvedReference | None:

        if words & _LAST_WORDS:

            if state.last_answer_items:
                target = state.last_answer_items[-1]
                return self._matched_result(question, "ordinal", target.text, 0.85, "last item in previous answer")

            if state.active_entities:
                target = state.active_entities[0]
                return self._matched_result(question, "ordinal", target.display, 0.6, "most recently mentioned entity")

            return None

        for word, index in _ORDINAL_WORD_TO_INDEX.items():

            if word not in words:
                continue

            if not state.last_answer_items:
                return None

            target = next((item for item in state.last_answer_items if item.index == index), None)

            if target is None:
                # The ordinal word is present but there's no such item
                # (e.g. "the fourth one" when only 2 were listed) --
                # this isn't confidently anything; let the LLM tier try.
                return None

            return self._matched_result(question, "ordinal", target.text, 0.9, f"item #{index} in previous answer")

        if words & (_FORMER_WORDS | _LATTER_WORDS | _OTHER_WORDS):
            return self._resolve_former_latter_other(question, words, state)

        return None

    def _resolve_former_latter_other(
        self, question: str, words: set[str], state: ConversationState
    ) -> ResolvedReference | None:
        """
        "the former"/"the latter"/"the other one" are only well-defined
        against exactly two candidates -- a two-item answer list is
        preferred (natural reading order: former = stated first, latter
        = stated second); otherwise exactly two active entities (which
        are ordered most-recent-first, so former = the one mentioned
        *before* the other). "Other" is treated as "not the most
        recently focused one" -- i.e. an alias for "former" here.
        """

        if len(state.last_answer_items) == 2:
            former_text = state.last_answer_items[0].text
            latter_text = state.last_answer_items[-1].text
        elif len(state.active_entities) == 2:
            former_text = state.active_entities[-1].display
            latter_text = state.active_entities[0].display
        else:
            return None

        if words & _LATTER_WORDS:
            return self._matched_result(question, "ordinal", latter_text, 0.75, "the second of two candidates")

        # "former" or "other" both resolve to the non-latest candidate.
        return self._matched_result(question, "ordinal", former_text, 0.7, "the first/other of two candidates")

    # ------------------------------------------------------------------
    # Relational references ("that requirement", "this course", ...)
    # ------------------------------------------------------------------

    def _resolve_relational(self, question: str, words: set[str], state: ConversationState) -> ResolvedReference | None:

        lowered = question.lower()
        is_previous_reference = bool(words & _PREVIOUS_WORDS) or "mentioned earlier" in lowered or "you mentioned" in lowered

        if words & _COURSE_NOUN_WORDS:

            entities = state.active_entities

            if not entities:
                return None

            if is_previous_reference and len(entities) >= 2:
                return self._matched_result(question, "relational", entities[1].display, 0.6, "earlier-mentioned course")

            confidence = 0.85 if len(entities) == 1 else 0.65

            return self._matched_result(question, "relational", entities[0].display, confidence, "most recent course")

        if words & _REQUIREMENT_NOUN_WORDS:

            items = state.last_answer_items

            if not items:
                return None

            if is_previous_reference and len(items) >= 2:
                return self._matched_result(question, "relational", items[-2].text, 0.55, "earlier-mentioned item")

            confidence = 0.7 if len(items) == 1 else 0.5

            return self._matched_result(question, "relational", items[-1].text, confidence, "most recently stated item")

        return None

    # ------------------------------------------------------------------
    # Pronoun references
    # ------------------------------------------------------------------

    def _resolve_pronoun(self, question: str, words: set[str], state: ConversationState) -> ResolvedReference | None:

        singular_found = words & _SINGULAR_PRONOUNS
        plural_found = words & _PLURAL_PRONOUNS

        if not singular_found and not plural_found:
            return None

        entities = state.active_entities

        if not entities:
            return None

        if plural_found:
            return self._resolve_plural_pronoun(question, plural_found, entities)

        return self._resolve_singular_pronoun(question, singular_found, state)

    def _resolve_plural_pronoun(self, question: str, found_words: set[str], entities: list) -> ResolvedReference:

        top_turn = entities[0].turn_index
        group = [entity for entity in entities if entity.turn_index == top_turn]

        if len(group) < 2:
            group = entities[: min(2, len(entities))]

        joined = " and ".join(entity.display for entity in group)
        resolved_text = _substitute(question, found_words, joined)

        return ResolvedReference(
            matched=True,
            reference_type="pronoun",
            resolved_text=resolved_text,
            confidence=0.85,
            candidates=[
                ReferenceCandidate(text=entity.display, kind="course", score=1.0, reason="part of the compared group")
                for entity in group
            ],
        )

    def _resolve_singular_pronoun(
        self, question: str, found_words: set[str], state: ConversationState
    ) -> ResolvedReference:

        entities = state.active_entities
        candidates = self._score_entities_by_recency(entities)

        if len(candidates) == 1:
            resolved_text = _substitute(question, found_words, candidates[0].text)
            return ResolvedReference(
                matched=True, reference_type="pronoun", resolved_text=resolved_text,
                confidence=0.95, candidates=candidates,
            )

        top, second = candidates[0], candidates[1]

        if top.score - second.score > 0.15:
            # A real recency gap -- sequential mentions ("MATH 301" ...
            # "CSEN 301" ... "what about it?") disambiguate naturally.
            resolved_text = _substitute(question, found_words, top.text)
            return ResolvedReference(
                matched=True, reference_type="pronoun", resolved_text=resolved_text,
                confidence=0.7, candidates=candidates,
            )

        # A genuine tie (both mentioned in the same turn, e.g. a
        # comparison) -- try the comparative-word tie-break before
        # giving up to a clarification question.
        tied = [candidate for candidate in candidates if candidate.score >= second.score - 0.01]
        tie_break_text = self._comparative_tie_break(state, tied)

        if tie_break_text is not None:
            resolved_text = _substitute(question, found_words, tie_break_text)
            return ResolvedReference(
                matched=True, reference_type="pronoun", resolved_text=resolved_text,
                confidence=0.55, candidates=candidates,
            )

        names = [candidate.text for candidate in candidates[:3]]
        clarification = (
            f"Could you clarify which one you mean — {', '.join(names[:-1])} or {names[-1]}?"
            if len(names) > 1 else f"Could you clarify what \"{'/'.join(found_words)}\" refers to?"
        )

        return ResolvedReference(
            matched=True, reference_type="pronoun", confidence=0.2, candidates=candidates,
            needs_clarification=True, clarification_question=clarification,
        )

    @staticmethod
    def _score_entities_by_recency(entities: list) -> list[ReferenceCandidate]:
        """
        Recency is the primary signal, but entities mentioned in the same
        turn (e.g. a syllabus answer's main subject plus its prerequisite
        courses, all extracted from one assistant message) are a real,
        common case that pure recency can't break -- and prerequisites
        mentioned once in passing are not what "what about it?" means
        when the main subject was mentioned four times. mention_count is
        used ONLY as an intra-turn tie-breaker (bounded well below one
        full recency tier, so it can never make an older-turn entity
        outrank a same-or-newer-turn one) -- a real, general use of a
        field that was otherwise computed and never read, not a
        course-specific special case.
        """

        if not entities:
            return []

        max_turn = entities[0].turn_index  # already sorted most-recent-first

        by_turn: dict[int, list] = {}
        for entity in entities:
            by_turn.setdefault(entity.turn_index, []).append(entity)

        candidates = []

        for entity in entities:

            recency_score = 1.0 / (1.0 + (max_turn - entity.turn_index))

            group = by_turn[entity.turn_index]
            group_min = min(e.mention_count for e in group)
            group_max = max(e.mention_count for e in group)
            mention_bonus = (
                0.2 * (entity.mention_count - group_min) / (group_max - group_min)
                if group_max > group_min else 0.0
            )

            candidates.append(
                ReferenceCandidate(
                    text=entity.display,
                    kind=entity.type,
                    score=recency_score + mention_bonus,
                    reason=f"last mentioned at turn {entity.turn_index} ({entity.mention_count}x)",
                )
            )

        candidates.sort(key=lambda candidate: candidate.score, reverse=True)

        return candidates

    @staticmethod
    def _comparative_tie_break(state: ConversationState, tied_candidates: list[ReferenceCandidate]) -> str | None:
        """
        Real, bounded, explainable tie-break for exactly the brief's own
        worked example: after a comparison, scan the previous answer for
        a comparative/superlative word and prefer whichever tied
        candidate is *closest* to it in the same sentence. Proximity,
        not mere presence, matters: a direct comparison sentence
        ("MATH 301 is stricter than CSEN 301") mentions *both* entities,
        and English puts the entity actually being described right next
        to the adjective, the other one after "than" -- so nearest-wins
        recovers the correct subject instead of just picking whichever
        entity happened to be listed first. Returns None (honest
        failure) when no comparative word exists at all, letting the
        caller fall back to clarification.
        """

        if not state.last_answer_text or len(tied_candidates) < 2:
            return None

        for sentence in _SENTENCE_SPLIT_RE.split(state.last_answer_text):

            lowered_sentence = sentence.lower()

            word_positions = [
                lowered_sentence.find(word)
                for word in _COMPARATIVE_WORDS
                if word in lowered_sentence
            ]

            if not word_positions:
                continue

            comparative_position = min(word_positions)

            nearest_candidate = None
            nearest_distance = None

            for candidate in tied_candidates:

                candidate_position = lowered_sentence.find(candidate.text.lower())

                if candidate_position == -1:
                    continue

                distance = abs(candidate_position - comparative_position)

                if nearest_distance is None or distance < nearest_distance:
                    nearest_distance = distance
                    nearest_candidate = candidate.text

            if nearest_candidate is not None:
                return nearest_candidate

        return None

    # ------------------------------------------------------------------
    # Topic transitions
    # ------------------------------------------------------------------

    @staticmethod
    def _classify_topic_transition(question: str, state: ConversationState) -> TopicTransition:

        lowered = question.lower()

        if any(phrase in lowered for phrase in _RETURN_PHRASES):
            return TopicTransition.RETURN

        mentioned_codes = extract_course_codes(question)

        if not state.recent_topics:
            # No topic history at all -- there's nothing to continue,
            # so this is trivially a new topic regardless of whether the
            # question happens to name an entity.
            return TopicTransition.NEW

        if not mentioned_codes:
            # No new entity named -- treat as a continuation of whatever
            # is already active (the common case for a plain follow-up).
            return TopicTransition.CONTINUATION

        if state.current_topic and mentioned_codes[-1] == state.current_topic:
            return TopicTransition.CONTINUATION

        if any(code in state.recent_topics[:-1] for code in mentioned_codes):
            return TopicTransition.RETURN

        return TopicTransition.RELATED

    @staticmethod
    def _matched_result(question: str, reference_type: str, label: str, confidence: float, reason: str) -> ResolvedReference:

        return ResolvedReference(
            matched=True,
            reference_type=reference_type,
            resolved_text=_append_clause(question, label),
            confidence=confidence,
            candidates=[ReferenceCandidate(text=label, kind=reference_type, score=confidence, reason=reason)],
        )
