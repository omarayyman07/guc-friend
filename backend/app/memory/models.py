"""
Shared types for the memory system. A memory is a small, durable,
user-scoped fact extracted from a conversation -- never the raw
conversation itself.
"""

from enum import Enum

from pydantic import BaseModel, Field


class MemoryType(str, Enum):
    """
    Phase 11 extends Phase 3's original two-value set additively --
    stored in the same plain-TEXT `category` DB column (never SQL-enum-
    constrained), so this is a pure Python-side extension, not a schema
    change. SEMANTIC stays the general residual bucket for stable-but-
    not-more-specific facts (Phase 3's original examples); the
    extraction prompt's per-type examples steer the model toward the
    most specific applicable type when one applies.
    """

    SEMANTIC = "semantic"
    EPISODIC = "episodic"
    PREFERENCE = "preference"
    GOAL = "goal"
    PROFILE = "profile"
    TEMPORARY = "temporary"


# Old name kept as an alias -- nothing else in the codebase needs to be
# renamed simultaneously; `MemoryCategory.SEMANTIC` and
# `MemoryType.SEMANTIC` are the exact same enum member.
MemoryCategory = MemoryType


class MemoryImportance(str, Enum):

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class MemoryStatus(str, Enum):

    ACTIVE = "active"
    SUPERSEDED = "superseded"


class MemorySource(str, Enum):
    """
    Was this fact explicitly stated by the user, or inferred? Computed
    deterministically from the raw question text (see
    app/memory/policy.py::classify_source()) -- never left purely to
    the LLM's own judgment (Section 8/9).
    """

    EXPLICIT = "explicit"
    INFERRED_STRONG = "inferred_strong"
    INFERRED_WEAK = "inferred_weak"


class MemoryDecision(str, Enum):
    """What the extractor decided to do with one conversation turn."""

    NO_MEMORY = "NO_MEMORY"
    STORE_NEW = "STORE_NEW"
    UPDATE_EXISTING = "UPDATE_EXISTING"
    SUPERSEDE_EXISTING = "SUPERSEDE_EXISTING"


class MemoryRecord(BaseModel):
    """A stored memory as returned to callers (no embedding, no user_id)."""

    id: str
    memory: str
    category: MemoryType
    importance: MemoryImportance
    confidence: float = Field(ge=0.0, le=1.0)
    source: MemorySource = MemorySource.INFERRED_STRONG
    structured_value: dict | None = None
    created_at: str
    updated_at: str
    last_used_at: str | None = None
    expires_at: str | None = None
    access_count: int = 0
    supersedes_memory_id: str | None = None


class ExtractionResult(BaseModel):
    """The extractor's structured decision for one conversation turn."""

    decision: MemoryDecision
    memory: str | None = None
    category: MemoryType | None = None
    importance: MemoryImportance | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    # Computed deterministically (app/memory/policy.py::classify_source()),
    # never asked of the LLM -- see Section 8/9 of the Phase 11 brief.
    source: MemorySource = MemorySource.INFERRED_STRONG
    structured_value: dict | None = None
    # Set only for UPDATE_EXISTING / SUPERSEDE_EXISTING -- identifies which
    # stored memory this decision applies to.
    target_memory_id: str | None = None


class RetrievedMemory(BaseModel):
    """One memory as surfaced by retrieval, with its relevance to the current question."""

    id: str
    memory: str
    importance: MemoryImportance
    confidence: float
    relevance: float


class MemoryContext(BaseModel):
    """Bounded set of memories relevant to the current question, ready to inject into a prompt."""

    memories: list[RetrievedMemory] = Field(default_factory=list)
    context_text: str = ""
