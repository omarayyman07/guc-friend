"""Pure tests for app/memory/conflict.py -- no network, no database."""

from app.memory.conflict import resolve
from app.memory.models import ExtractionResult, MemoryCategory, MemoryDecision, MemoryImportance, MemorySource


def _existing(source="explicit", memory_id="mem-1"):
    return {"id": memory_id, "memory": "The user is a Computer Engineering major.", "source": source}


def _supersede_result(source):
    return ExtractionResult(
        decision=MemoryDecision.SUPERSEDE_EXISTING,
        memory="The user might be a different major.",
        category=MemoryCategory.PROFILE,
        importance=MemoryImportance.MEDIUM,
        confidence=0.4,
        source=source,
        target_memory_id="mem-1",
    )


def test_weak_inference_cannot_supersede_an_explicit_memory():
    result = resolve(_existing(source="explicit"), _supersede_result(MemorySource.INFERRED_WEAK.value))

    assert result.decision == MemoryDecision.NO_MEMORY


def test_explicit_statement_can_supersede_an_explicit_memory():
    result = resolve(_existing(source="explicit"), _supersede_result(MemorySource.EXPLICIT.value))

    assert result.decision == MemoryDecision.SUPERSEDE_EXISTING


def test_weak_inference_can_supersede_a_weakly_inferred_memory():
    result = resolve(_existing(source="inferred_weak"), _supersede_result(MemorySource.INFERRED_WEAK.value))

    assert result.decision == MemoryDecision.SUPERSEDE_EXISTING


def test_non_supersede_decisions_pass_through_unchanged():
    store_new = ExtractionResult(decision=MemoryDecision.STORE_NEW, memory="x", confidence=0.9)

    result = resolve(_existing(), store_new)

    assert result is store_new


def test_no_existing_memory_passes_through_unchanged():
    result = resolve(None, _supersede_result(MemorySource.INFERRED_WEAK.value))

    assert result.decision == MemoryDecision.SUPERSEDE_EXISTING
