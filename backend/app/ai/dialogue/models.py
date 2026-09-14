"""
Structured conversation state -- derived fresh from history on every
request, never persisted (see the package docstring in state_builder.py
for why that's the load-bearing design choice, not an implementation
detail). Every list here is explicitly bounded; nothing here is meant
to hold an entire conversation.
"""

from enum import Enum

from pydantic import BaseModel, Field


class TrackedEntity(BaseModel):
    """
    One thing the conversation has been talking about. `type` is a
    plain string, not a closed enum -- "course"/"topic"/"answer_item"
    are the only kinds actually populated today (the ones with a real,
    deterministic detection mechanism), but a future kind is additive,
    not a schema change.
    """

    type: str
    value: str
    display: str
    turn_index: int
    mention_count: int = 1


class AnswerItem(BaseModel):
    """One parsed item from the assistant's most recent numbered/bulleted answer."""

    index: int
    text: str


class ConversationState(BaseModel):
    """
    Bounded, request-scoped conversation state -- built once per request
    from the message history already flowing through the orchestrator.
    Never written to a database, never reused across requests: it cannot
    become long-term memory by construction, not just by policy.
    """

    active_entities: list[TrackedEntity] = Field(default_factory=list)
    recent_topics: list[str] = Field(default_factory=list)
    current_topic: str | None = None
    last_answer_items: list[AnswerItem] = Field(default_factory=list)
    last_answer_text: str | None = None
    turn_count: int = 0


class TopicTransition(str, Enum):

    CONTINUATION = "continuation"
    RELATED = "related"
    NEW = "new"
    RETURN = "return"


class ReferenceCandidate(BaseModel):
    """One scored antecedent candidate considered while resolving a reference."""

    text: str
    kind: str
    score: float
    reason: str


class ResolvedReference(BaseModel):
    """
    The reference resolver's structured verdict for one question against
    one ConversationState. `matched=False` means no explicit reference
    pattern (pronoun/ordinal/relational) was even detected -- the caller
    should fall through to the existing LLM-based rewriter for that case,
    not treat it as a failure.
    """

    matched: bool = False
    reference_type: str | None = None  # "pronoun" | "ordinal" | "relational"
    resolved_text: str | None = None
    confidence: float = 0.0
    candidates: list[ReferenceCandidate] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: str | None = None
    topic_transition: TopicTransition = TopicTransition.CONTINUATION
