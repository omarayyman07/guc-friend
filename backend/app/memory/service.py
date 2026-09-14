"""
The one interface the orchestrator and the /memory API talk to. Wraps
storage + retrieval + extraction, applies the confidence floor and
importance-driven expiry, and turns an ExtractionResult into an actual
create/update/supersede in the database.
"""

import time

from . import lifecycle
from . import policy
from .database import MemoryDatabase
from .extractor import MemoryExtractor
from .models import MemoryContext, MemoryDecision, MemoryRecord
from .retriever import MemoryRetriever
from ..ai.models import Intent
from ..config import MEMORY_ENABLED, MEMORY_MIN_CONFIDENCE, MEMORY_MIN_RELEVANCE
from ..observability.logging import get_logger

logger = get_logger("memory")

# Bounded confirmation-strengthening bump (Section 12): a literal
# repeat of an existing memory's exact text nudges confidence up a
# little instead of writing a near-duplicate row -- capped at 1.0.
_REPEATED_CONFIRMATION_BUMP = 0.05


def _normalized_text(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


class MemoryService:

    def __init__(self, embedding_model, llm_client, database: MemoryDatabase | None = None):
        self.database = database or MemoryDatabase()
        self._embedding_model = embedding_model
        self.retriever = MemoryRetriever(self.database, embedding_model)
        self.extractor = MemoryExtractor(llm_client, self.retriever)

    def retrieve(self, user_id: str, question: str, log_extra: dict | None = None) -> MemoryContext:
        """
        Relevant memories for the current question. Never raises --
        any failure returns an empty context and logs, so memory can
        never break the answer path.
        """

        log_extra = log_extra or {}

        if not MEMORY_ENABLED:
            return MemoryContext()

        logger.info("memory_retrieval_started", extra=log_extra)
        start = time.monotonic()

        try:
            context = self.retriever.retrieve(user_id, question, min_relevance=MEMORY_MIN_RELEVANCE)

            max_relevance = max((memory.relevance for memory in context.memories), default=0.0)
            avg_confidence = (
                sum(memory.confidence for memory in context.memories) / len(context.memories)
                if context.memories else 0.0
            )

            logger.info(
                "memory_retrieval_completed",
                extra={
                    **log_extra,
                    "count": len(context.memories),
                    "max_relevance": round(max_relevance, 3),
                    "avg_confidence": round(avg_confidence, 3),
                    "latency_ms": round((time.monotonic() - start) * 1000),
                },
            )

            return context

        except Exception as error:
            logger.error("memory_retrieval_failed", extra={**log_extra, "error": str(error)})
            return MemoryContext()

    def extract_and_store(
        self,
        user_id: str,
        question: str,
        answer: str,
        intent: Intent,
        source_chat_id: str | None,
        source_message_id: int | None,
        log_extra: dict | None = None,
    ) -> None:
        """
        Runs after the answer has already been generated and returned
        (called from a background task). Never raises.
        """

        log_extra = log_extra or {}

        if not MEMORY_ENABLED:
            return

        try:
            if not self.extractor.should_consider(question, intent):
                return

            logger.info("memory_extraction_started", extra=log_extra)
            start = time.monotonic()

            result, existing = self.extractor.extract(user_id, question, answer)

            logger.info(
                "memory_extraction_completed",
                extra={
                    **log_extra,
                    "decision": result.decision.value,
                    "latency_ms": round((time.monotonic() - start) * 1000),
                },
            )

            if result.decision == MemoryDecision.NO_MEMORY:
                return

            if result.confidence < MEMORY_MIN_CONFIDENCE:
                logger.info(
                    "memory_extraction_below_confidence_floor",
                    extra={**log_extra, "confidence": result.confidence},
                )
                return

            expires_at = lifecycle.expiry_for(result.category.value, result.importance.value, result.structured_value)

            if result.decision == MemoryDecision.STORE_NEW:

                embedding = self._embedding_model.embed_query(result.memory)

                created = self.database.create_memory(
                    user_id=user_id,
                    category=result.category.value,
                    memory=result.memory,
                    embedding=embedding,
                    importance=result.importance.value,
                    confidence=result.confidence,
                    source_chat_id=source_chat_id,
                    source_message_id=source_message_id,
                    expires_at=expires_at,
                    source=result.source,
                    structured_value=result.structured_value,
                )

                logger.info(
                    "memory_created",
                    extra={**log_extra, "memory_id": created["id"], "memory_type": result.category.value},
                )

            elif result.decision == MemoryDecision.UPDATE_EXISTING and result.target_memory_id and existing:

                if _normalized_text(result.memory) == _normalized_text(existing.get("memory", "")):
                    # A literal repeat of the same fact -- strengthen the
                    # existing memory (confidence + access_count) rather
                    # than rewriting it with identical content
                    # (Section 12's "repeated confirmation").
                    new_confidence = min(1.0, existing.get("confidence", result.confidence) + _REPEATED_CONFIRMATION_BUMP)
                    self.database.bump_confidence(result.target_memory_id, new_confidence)

                    logger.info(
                        "memory_confirmed",
                        extra={**log_extra, "memory_id": result.target_memory_id, "confidence": new_confidence},
                    )
                else:

                    embedding = self._embedding_model.embed_query(result.memory)

                    self.database.update_memory(
                        memory_id=result.target_memory_id,
                        memory=result.memory,
                        embedding=embedding,
                        importance=result.importance.value,
                        confidence=result.confidence,
                    )

                    logger.info("memory_updated", extra={**log_extra, "memory_id": result.target_memory_id})

            elif result.decision == MemoryDecision.SUPERSEDE_EXISTING and result.target_memory_id:

                logger.info(
                    "memory_conflict_detected",
                    extra={**log_extra, "old_memory_id": result.target_memory_id},
                )

                embedding = self._embedding_model.embed_query(result.memory)

                self.database.supersede_memory(result.target_memory_id)

                created = self.database.create_memory(
                    user_id=user_id,
                    category=result.category.value,
                    memory=result.memory,
                    embedding=embedding,
                    importance=result.importance.value,
                    confidence=result.confidence,
                    source_chat_id=source_chat_id,
                    source_message_id=source_message_id,
                    expires_at=expires_at,
                    source=result.source,
                    structured_value=result.structured_value,
                    supersedes_memory_id=result.target_memory_id,
                )

                logger.info(
                    "memory_superseded",
                    extra={**log_extra, "old_memory_id": result.target_memory_id, "new_memory_id": created["id"]},
                )

        except Exception as error:
            logger.error("memory_extraction_failed", extra={**log_extra, "error": str(error)})

    def list_memories(self, user_id: str) -> list[MemoryRecord]:

        rows = self.database.list_memories(user_id)

        return [_to_record(row) for row in rows]

    def edit_memory(
        self, user_id: str, memory_id: str, memory: str | None = None, importance: str | None = None
    ) -> MemoryRecord | None:
        """
        Direct user-initiated correction (Section 21 -- explicitly
        deferred in Phase 3, added here). A direct edit is definitionally
        an EXPLICIT statement, so `source` is set accordingly regardless
        of what the memory previously was. Returns None if the memory
        doesn't exist or belongs to another user -- the caller (the
        PATCH route) turns that into a 404, same as delete.
        """

        existing = self.database.get_memory(user_id, memory_id)

        if existing is None:
            return None

        new_text = memory if memory is not None else existing["memory"]
        new_importance = importance if importance is not None else existing["importance"]

        embedding = self._embedding_model.embed_query(new_text) if memory is not None else existing["embedding"]

        self.database.update_memory(
            memory_id=memory_id,
            memory=new_text,
            embedding=embedding,
            importance=new_importance,
            confidence=max(existing["confidence"], policy.EXPLICIT_CONFIDENCE_FLOOR),
            source="explicit",
        )

        logger.info("memory_updated", extra={"memory_id": memory_id, "source": "user_edit"})

        updated = self.database.get_memory(user_id, memory_id)

        return _to_record(updated)

    def delete_memory(self, user_id: str, memory_id: str) -> bool:

        deleted = self.database.delete_memory(user_id, memory_id)

        if deleted:
            logger.info("memory_deleted", extra={"memory_id": memory_id})

        return deleted

    def delete_all_memories(self, user_id: str) -> int:

        count = self.database.delete_all_memories(user_id)

        logger.info("memory_deleted", extra={"count": count, "scope": "all"})

        return count


def _to_record(row: dict) -> MemoryRecord:

    return MemoryRecord(
        id=row["id"],
        memory=row["memory"],
        category=row["category"],
        importance=row["importance"],
        confidence=row["confidence"],
        source=row.get("source") or "inferred_strong",
        structured_value=row.get("structured_value"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        last_used_at=row.get("last_used_at"),
        expires_at=row.get("expires_at"),
        access_count=row.get("access_count") or 0,
        supersedes_memory_id=row.get("supersedes_memory_id"),
    )
