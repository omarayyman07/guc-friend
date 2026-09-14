"""
Source-authority model: a small, explicit tier-per-document-type table,
not a hardcoded ranking baked into the reranker or contradiction logic.
One source of truth, read by both app/rag/reranker.py (a scoring term)
and app/ai/context_manager.py (contradiction resolution).

This is a structural mapping, not a tunable scalar -- kept as a plain
in-code dict (like the project's existing _INTENT_TO_PIPELINE and
_TIER_LIMITS tables) rather than env-var-driven, since a dict has no
sane single-value env representation.

Tiers reflect what the real documents actually are, not a speculative
university-wide policy: official regulations/policies outrank a specific
course's own syllabus and administrative schedules, which outrank
one-off announcements and assignment/solution material. Documents whose
type couldn't be determined get an explicit "unspecified" tier rather
than silently inheriting the highest or lowest score.
"""

UNSPECIFIED_TIER = "unspecified"

AUTHORITY_TIERS: dict[str, float] = {
    "regulation": 1.0,
    "syllabus": 0.75,
    "schedule": 0.75,
    "announcement": 0.6,
    "assignment": 0.45,
    "other": 0.4,
    UNSPECIFIED_TIER: 0.4,
}


def authority_tier(document_type: str | None) -> str:
    """The tier label for a document_type -- UNSPECIFIED_TIER when unknown or unrecognized."""

    if document_type and document_type in AUTHORITY_TIERS:
        return document_type

    return UNSPECIFIED_TIER


def authority_score(document_type: str | None) -> float:
    """The numeric score (0-1) used in reranking/contradiction resolution."""

    return AUTHORITY_TIERS[authority_tier(document_type)]


def higher_authority(document_type_a: str | None, document_type_b: str | None) -> str | None:
    """Returns 'a', 'b', or None if tied -- the direct comparison contradiction resolution needs."""

    score_a = authority_score(document_type_a)
    score_b = authority_score(document_type_b)

    if score_a > score_b:
        return "a"
    if score_b > score_a:
        return "b"

    return None
