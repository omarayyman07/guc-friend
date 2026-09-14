"""
Bounded, deterministic multi-factor memory relevance scoring (Section
13) -- replaces "sort by raw cosine similarity alone" with a composite
score that also weighs confidence, importance, and recency. No LLM
call, no new dependency (pure arithmetic over fields already stored).

This is the direct, targeted fix for the pre-existing MEM-002 finding
(Phase 3/6): a memory that's only coincidentally embedding-close to the
question -- but low-confidence, old, and low-importance -- now also has
to clear a combined bar, not just a raw similarity bar. It is re-tested
honestly in the Phase 11 evaluation, not assumed to fully resolve it --
Phase 6 already documented this as a real embedding-model calibration
property that a ranking formula alone is not guaranteed to eliminate.
"""

from datetime import datetime, timezone

from .models import MemoryImportance

_IMPORTANCE_WEIGHT = {
    MemoryImportance.HIGH.value: 1.0,
    MemoryImportance.MEDIUM.value: 0.7,
    MemoryImportance.LOW.value: 0.4,
}

# Similarity still dominates -- it's the actual relevance signal;
# confidence/importance/recency are refinements on top of it, not a
# replacement for it. Weights sum to 1.0 for an interpretable [0, ~1]
# composite score.
_SIMILARITY_WEIGHT = 0.6
_CONFIDENCE_WEIGHT = 0.2
_IMPORTANCE_SCORE_WEIGHT = 0.1
_RECENCY_WEIGHT = 0.1

# A bounded, explainable half-life decay -- not an unbounded
# exponential and not a hard cliff. A memory not touched/created in
# this many days has its recency contribution roughly halved again.
_RECENCY_HALF_LIFE_DAYS = 90.0


def _recency_score(memory: dict) -> float:

    timestamp = memory.get("last_used_at") or memory.get("created_at")

    if not timestamp:
        return 0.5

    try:
        when = datetime.fromisoformat(timestamp)
    except ValueError:
        return 0.5

    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)

    age_days = max(0.0, (datetime.now(timezone.utc) - when).total_seconds() / 86400)

    return 0.5 ** (age_days / _RECENCY_HALF_LIFE_DAYS)


def score_memory(memory: dict, similarity: float) -> float:
    """A bounded [0, ~1] composite relevance score for one memory row against one already-computed similarity value."""

    confidence = float(memory.get("confidence", 0.5))
    importance_weight = _IMPORTANCE_WEIGHT.get(memory.get("importance"), 0.5)
    recency = _recency_score(memory)

    return (
        _SIMILARITY_WEIGHT * similarity
        + _CONFIDENCE_WEIGHT * confidence
        + _IMPORTANCE_SCORE_WEIGHT * importance_weight
        + _RECENCY_WEIGHT * recency
    )


def rank_memories(scored_by_similarity: list[tuple[dict, float]]) -> list[tuple[dict, float]]:
    """
    Takes (memory, similarity) pairs -- already filtered by a raw
    similarity floor upstream (MemoryRetriever.find_similar()'s
    min_similarity, unchanged) -- and returns (memory, composite_score)
    pairs re-sorted by the composite score. The composite score is what
    MemoryRetriever now surfaces as `relevance`, since it's the actual
    ranking criterion applied.
    """

    scored = [(memory, score_memory(memory, similarity)) for memory, similarity in scored_by_similarity]
    scored.sort(key=lambda pair: pair[1], reverse=True)

    return scored
