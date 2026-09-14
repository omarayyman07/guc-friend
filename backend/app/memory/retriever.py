import math

from .models import MemoryContext, RetrievedMemory
from .ranking import rank_memories
from ..config import MEMORY_MAX_CONTEXT_TOKENS, MEMORY_MAX_RESULTS, MEMORY_MIN_CONFIDENCE


def _cosine_similarity(a: list[float], b: list[float]) -> float:

    if not a or not b:
        return 0.0

    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))

    if norm_a == 0 or norm_b == 0:
        return 0.0

    return dot / (norm_a * norm_b)


def _confidence_label(confidence: float) -> str:

    if confidence >= 0.8:
        return "high"

    if confidence >= 0.5:
        return "moderate"

    return "low"


class MemoryRetriever:
    """
    Finds memories relevant to the current question via cosine
    similarity over one user's active memories. Reuses the project's
    existing local embedding model (a shared instance passed in, never
    a second copy loaded into memory) -- no vector database. Memory
    sets are small per user (tens of rows at most), so a linear scan in
    pure Python is fast enough and avoids a new dependency (no numpy in
    requirements.txt).
    """

    def __init__(self, database, embedding_model):
        self._database = database
        self._embedding_model = embedding_model

    def find_similar(
        self,
        user_id: str,
        text: str,
        min_similarity: float = 0.0,
    ) -> list[tuple[dict, float]]:
        """
        (memory_row, similarity) pairs at or above min_similarity, most
        similar first. Shared by both question-relevance retrieval and
        the extractor's dedup/conflict search.
        """

        memories = self._database.get_active_memories(user_id)

        if not memories:
            return []

        query_embedding = self._embedding_model.embed_query(text)

        scored = [
            (memory, _cosine_similarity(query_embedding, memory["embedding"]))
            for memory in memories
        ]

        scored = [pair for pair in scored if pair[1] >= min_similarity]
        scored.sort(key=lambda pair: pair[1], reverse=True)

        return scored

    def retrieve(
        self, user_id: str, question: str, min_relevance: float, min_confidence: float = MEMORY_MIN_CONFIDENCE
    ) -> MemoryContext:
        """
        Bounded, relevant memory context for the current question --
        capped by item count (MEMORY_MAX_RESULTS) and a rough character
        budget (MEMORY_MAX_CONTEXT_TOKENS), so memory can never blow up
        the prompt regardless of how many facts a user has accumulated.

        The similarity floor (min_relevance) still gates which memories
        are even candidates -- unchanged. A confidence floor
        (min_confidence, Section 9/19: "confidence must influence...
        whether it is retrieved") is new in Phase 11 -- previously only
        applied at storage time, so a low-confidence memory that somehow
        existed could still be retrieved and presented, just with a
        "low" label; now it's excluded from retrieval outright, not just
        deprioritized. Among the memories that clear both floors,
        Phase 11's ranking.rank_memories() re-sorts by a composite score
        (similarity + confidence + importance + recency), not raw
        similarity alone (Section 13) -- the `relevance` field on each
        returned RetrievedMemory now reflects that composite score,
        since it's the actual criterion that decided inclusion order.
        """

        scored = self.find_similar(user_id, question, min_similarity=min_relevance)
        scored = [pair for pair in scored if pair[0]["confidence"] >= min_confidence]

        if not scored:
            return MemoryContext()

        ranked = rank_memories(scored)

        retrieved = []
        parts = []
        budget = MEMORY_MAX_CONTEXT_TOKENS

        for memory, composite_score in ranked[:MEMORY_MAX_RESULTS]:

            line = f"- {memory['memory']} (confidence: {_confidence_label(memory['confidence'])})"

            if parts and budget - len(line) < 0:
                # Already have at least one memory within budget --
                # stop rather than truncate a fact mid-sentence.
                break

            parts.append(line)
            budget -= len(line)

            retrieved.append(
                RetrievedMemory(
                    id=memory["id"],
                    memory=memory["memory"],
                    importance=memory["importance"],
                    confidence=memory["confidence"],
                    relevance=round(composite_score, 4),
                )
            )

        self._database.touch_last_used([item.id for item in retrieved])

        return MemoryContext(memories=retrieved, context_text="\n".join(parts))
