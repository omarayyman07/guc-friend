"""
Deterministic conflict-resolution overlay on top of the extractor's own
LLM-based UPDATE/SUPERSEDE/STORE_NEW decision (Sections 11, 17): the
one real, testable implementation of "EXPLICIT CURRENT STATEMENT > ...
> WEAK INFERENCE" -- not a restatement of the precedence rule in a
docstring. The LLM's decision passes through unchanged in every case
except one narrow, explainable override.
"""

from .models import ExtractionResult, MemoryDecision, MemorySource
from ..observability.logging import get_logger

logger = get_logger("memory")


def resolve(existing: dict | None, result: ExtractionResult) -> ExtractionResult:
    """
    A weakly-inferred new statement must never silently overwrite an
    explicit existing memory, regardless of what the LLM itself
    decided -- downgrades that one specific case to NO_MEMORY (the weak
    inference is discarded, the explicit memory is left untouched).
    Every other decision (STORE_NEW, UPDATE_EXISTING, a SUPERSEDE from
    an explicit or inferred_strong statement) passes through unchanged.
    """

    if result.decision != MemoryDecision.SUPERSEDE_EXISTING or existing is None:
        return result

    existing_source = existing.get("source") or MemorySource.INFERRED_STRONG.value

    if result.source == MemorySource.INFERRED_WEAK.value and existing_source == MemorySource.EXPLICIT.value:

        logger.info(
            "memory_discarded",
            extra={
                "reason": "weak_inference_cannot_supersede_explicit_memory",
                "existing_memory_id": existing.get("id"),
            },
        )

        return ExtractionResult(decision=MemoryDecision.NO_MEMORY)

    return result
