"""
Structured verification output. `status`/`overlap` are kept for
backward compatibility -- they're exactly the shape the `messages`
table's `verification` column and the public `Verification` API model
already expect, so VerificationResult.legacy_dict() can drop straight
into both without either needing to change.
"""

from enum import Enum

from pydantic import BaseModel, Field


class RecommendedAction(str, Enum):

    PASS = "PASS"
    REVISE = "REVISE"
    FALLBACK = "FALLBACK"


class VerificationResult(BaseModel):

    passed: bool
    confidence: str  # "HIGH" | "MEDIUM" | "LOW" -- app/ai/confidence.py's own constants
    answer_relevant: bool
    evidence_supported: float = Field(ge=0.0, le=1.0)
    citation_quality: float = Field(ge=0.0, le=1.0)
    hallucination_detected: bool
    unsupported_claims: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    recommended_action: RecommendedAction

    # Legacy fields -- what verifier.py has always produced, preserved so
    # the DB column / public API shape never has to change.
    status: str
    overlap: float

    def legacy_dict(self) -> dict:
        return {"status": self.status, "overlap": self.overlap}
