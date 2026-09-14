"""
Type-aware memory lifecycle policy (Sections 5, 6, 18, 20): how long a
memory should live before it auto-expires. Replaces Phase 3's
importance-only rule with one that also accounts for memory_type,
without changing that original rule for the types it already served
correctly (a MEDIUM/HIGH-importance semantic/episodic/preference/
profile memory still never auto-expires).
"""

from datetime import datetime, timedelta, timezone

from .models import MemoryImportance, MemoryType
from ..config import MEMORY_RETENTION_DAYS, MEMORY_TEMPORARY_RETENTION_HOURS

# A completed/abandoned/superseded goal is kept a while for reference
# (e.g. "did I finish X?") but not indefinitely -- reuses the same
# MEMORY_RETENTION_DAYS window as a LOW-importance memory, a deliberate
# reuse rather than inventing a third, arbitrary duration.
_RESOLVED_GOAL_STATUSES = {"completed", "abandoned", "superseded"}


def expiry_for(memory_type: str, importance: str, structured_value: dict | None = None) -> str | None:
    """
    Returns an ISO expiry timestamp, or None for "does not auto-expire
    on its own -- only supersession or explicit deletion removes it."
    """

    now = datetime.now(timezone.utc)

    if memory_type == MemoryType.TEMPORARY.value:
        # Section 6: temporary information must never silently become
        # permanent, regardless of how important the LLM judged it.
        return (now + timedelta(hours=MEMORY_TEMPORARY_RETENTION_HOURS)).isoformat()

    if memory_type == MemoryType.GOAL.value and structured_value:

        goal_status = structured_value.get("status")

        if goal_status in _RESOLVED_GOAL_STATUSES:
            return (now + timedelta(days=MEMORY_RETENTION_DAYS)).isoformat()

    if importance != MemoryImportance.LOW.value:
        return None

    return (now + timedelta(days=MEMORY_RETENTION_DAYS)).isoformat()
