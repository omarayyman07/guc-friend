"""Pure tests for app/memory/ranking.py -- no network, no database."""

from datetime import datetime, timedelta, timezone

from app.memory.ranking import rank_memories, score_memory


def _memory(confidence=0.9, importance="HIGH", last_used_at=None, created_at=None):
    now = datetime.now(timezone.utc).isoformat()
    return {
        "confidence": confidence,
        "importance": importance,
        "last_used_at": last_used_at,
        "created_at": created_at or now,
    }


def test_higher_similarity_scores_higher_all_else_equal():
    memory = _memory()

    assert score_memory(memory, 0.9) > score_memory(memory, 0.3)


def test_higher_confidence_scores_higher_at_equal_similarity():
    high_confidence = _memory(confidence=0.95)
    low_confidence = _memory(confidence=0.3)

    assert score_memory(high_confidence, 0.5) > score_memory(low_confidence, 0.5)


def test_higher_importance_scores_higher_at_equal_similarity_and_confidence():
    high = _memory(importance="HIGH")
    low = _memory(importance="LOW")

    assert score_memory(high, 0.5) > score_memory(low, 0.5)


def test_older_memory_scores_lower_at_equal_similarity_and_confidence():
    recent = _memory(created_at=datetime.now(timezone.utc).isoformat())
    old = _memory(created_at=(datetime.now(timezone.utc) - timedelta(days=365)).isoformat())

    assert score_memory(recent, 0.5) > score_memory(old, 0.5)


def test_score_is_bounded_between_zero_and_roughly_one():
    memory = _memory(confidence=1.0, importance="HIGH")

    assert 0.0 <= score_memory(memory, 1.0) <= 1.01


def test_rank_memories_reorders_by_composite_score_not_raw_similarity():
    """
    A slightly-lower-similarity but high-confidence/high-importance/
    recent memory can outrank a slightly-higher-similarity but
    low-confidence/low-importance/old one -- this is the actual MEM-002
    fix mechanism, exercised directly.
    """

    strong = _memory(confidence=0.95, importance="HIGH")
    weak = _memory(confidence=0.2, importance="LOW", created_at=(datetime.now(timezone.utc) - timedelta(days=300)).isoformat())

    ranked = rank_memories([(weak, 0.55), (strong, 0.5)])

    assert ranked[0][0] is strong


def test_rank_memories_preserves_input_count():
    memories = [(_memory(), 0.4), (_memory(), 0.6), (_memory(), 0.2)]

    ranked = rank_memories(memories)

    assert len(ranked) == 3
