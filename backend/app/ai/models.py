"""
Shared Pydantic models for the AI orchestration layer. Centralized here
so intent_classifier / conversation_manager / orchestrator all speak
the same structured types instead of passing around ad-hoc dicts.
"""

from enum import Enum

from pydantic import BaseModel, Field


class Intent(str, Enum):

    GREETING = "GREETING"
    CASUAL_CONVERSATION = "CASUAL_CONVERSATION"
    KNOWLEDGE_QUESTION = "KNOWLEDGE_QUESTION"
    FOLLOW_UP = "FOLLOW_UP"
    CLARIFICATION = "CLARIFICATION"
    COMPARISON = "COMPARISON"
    PROCEDURAL = "PROCEDURAL"
    CALCULATION = "CALCULATION"
    UNKNOWN = "UNKNOWN"


class IntentResult(BaseModel):

    intent: Intent
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str


class ContextResolution(BaseModel):

    resolved_question: str
    is_follow_up: bool
    referenced_topic: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    # Phase 9: set when the deterministic dialogue resolver (see
    # app/ai/dialogue/) found a genuinely ambiguous reference (e.g. "it"
    # after a comparison, with no disambiguating signal) -- the
    # orchestrator short-circuits to `clarification_question` instead of
    # guessing. False/None for every pre-Phase-9 code path.
    needs_clarification: bool = False
    clarification_question: str | None = None


class OrchestratorResult(BaseModel):
    """
    Internal representation of a completed request. Not the public API
    response model (see app/main.py's QuestionResponse) -- this carries
    more than what's exposed externally (pipeline, intent, metadata),
    per the "don't leak internal debugging info through the public API"
    rule.
    """

    intent: str
    confidence: float | None = None
    answer: str
    sources: list[dict] = Field(default_factory=list)
    request_id: str | None = None
    pipeline: str
    chat_id: str
    message_id: int | None = None
    verification: dict | None = None
    metadata: dict = Field(default_factory=dict)
