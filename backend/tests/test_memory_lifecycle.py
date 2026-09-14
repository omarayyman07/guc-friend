"""Pure tests for app/memory/lifecycle.py -- no network, no database."""

from datetime import datetime, timedelta, timezone

from app.memory.lifecycle import expiry_for
from app.memory.models import MemoryImportance, MemoryType


def _parse(ts):
    return datetime.fromisoformat(ts)


def test_temporary_memory_always_gets_a_short_ttl_regardless_of_importance():
    expiry = expiry_for(MemoryType.TEMPORARY.value, MemoryImportance.HIGH.value)

    assert expiry is not None
    remaining = _parse(expiry) - datetime.now(timezone.utc)
    assert timedelta(hours=0) < remaining <= timedelta(hours=25)


def test_resolved_goal_gets_a_bounded_reference_ttl():
    expiry = expiry_for(
        MemoryType.GOAL.value, MemoryImportance.HIGH.value, structured_value={"status": "completed"}
    )

    assert expiry is not None


def test_active_goal_does_not_auto_expire():
    expiry = expiry_for(
        MemoryType.GOAL.value, MemoryImportance.HIGH.value, structured_value={"status": "active"}
    )

    assert expiry is None


def test_low_importance_non_special_type_still_expires_per_phase3_rule():
    expiry = expiry_for(MemoryType.SEMANTIC.value, MemoryImportance.LOW.value)

    assert expiry is not None


def test_medium_or_high_importance_semantic_memory_never_auto_expires():
    assert expiry_for(MemoryType.SEMANTIC.value, MemoryImportance.MEDIUM.value) is None
    assert expiry_for(MemoryType.SEMANTIC.value, MemoryImportance.HIGH.value) is None


def test_preference_and_profile_types_follow_the_same_importance_rule():
    assert expiry_for(MemoryType.PREFERENCE.value, MemoryImportance.HIGH.value) is None
    assert expiry_for(MemoryType.PROFILE.value, MemoryImportance.LOW.value) is not None
