from ..config import LEXICAL_SEARCH_ENABLED
from ..database import VectorDatabase
from ..ingestion.embeddings import EmbeddingModel
from ..knowledge.database import KnowledgeDatabase
from ..knowledge.identity import document_id_from_filename
from .fusion import reciprocal_rank_fusion
from .normalization import extract_identifiers, normalize_query
from .query_rewriter import QueryRewriter

# How many fused candidates survive to reach the reranker, relative to
# top_k -- bounded on purpose (Section 21: never an unbounded list),
# but a little wider than top_k alone since fusion merges three
# independent sources that each contribute up to top_k of their own.
_FUSION_CANDIDATE_CAP_MULTIPLIER = 2


class Retriever:
    """
    Retrieves relevant knowledge from the GUC knowledge base.

    Designed to work with a large and diverse collection of documents,
    rather than being tied to a particular course, PDF, semester, or
    document type.

    retrieve()'s public signature and return shape are unchanged from
    before Phase 8 -- internally it now stages three independent
    candidate-generation paths (vector/semantic, lexical/FTS5, and exact
    identifier matching) and merges them with Reciprocal Rank Fusion
    before a bounded, metadata-aware broadening fallback and a soft
    metadata boost. This is what lets an exact course-code or number
    query succeed even when the embedding model alone wouldn't rank the
    right chunk into a small semantic top_k.
    """

    def __init__(
        self,
        top_k: int = 20,
    ):

        print("Initializing retriever...")

        self.top_k = top_k

        print("Loading local embedding model...")

        self.embedding_model = EmbeddingModel()

        self.database = VectorDatabase()
        self.knowledge_database = KnowledgeDatabase()

        self.query_rewriter = QueryRewriter()

        print("Retriever ready.")

    def retrieve(
        self,
        query: str,
        history: list[dict] | None = None,
        resolved_query: str | None = None,
    ) -> list[dict]:

        query = query.strip()

        if not query:
            return []

        history = history or []

        # ---------------------------------------------------------
        # Rewrite the question for retrieval. If the caller already
        # ran context resolution (e.g. the orchestrator's context
        # resolution stage), reuse that result instead of resolving
        # the same (query, history) pair a second time.
        # ---------------------------------------------------------

        if resolved_query:
            retrieval_query = resolved_query
        else:
            retrieval_query = self.query_rewriter.rewrite(
                question=query,
                history=history,
            )

        if not retrieval_query:
            retrieval_query = query

        retrieval_query = retrieval_query.strip()

        print(
            f"Original question: {query}"
        )

        print(
            f"Retrieval query: {retrieval_query}"
        )

        normalized = normalize_query(retrieval_query)

        # ---------------------------------------------------------
        # Stage 1: normal top_k across all candidate sources.
        # Stage 2 (bounded, at most once): broaden top_k when Stage 1
        # produced too few candidates or the best vector match is weak.
        # This is candidate-generation breadth only -- the authoritative
        # "is this evidence good enough to answer from" decision happens
        # later, downstream, using the reranker's actual quality score.
        # ---------------------------------------------------------

        retrieved = self._gather_and_fuse(retrieval_query, normalized, self.top_k)

        if self._looks_weak(retrieved):

            broadened = self._gather_and_fuse(retrieval_query, normalized, self.top_k * 2)

            if len(broadened) > len(retrieved):
                retrieved = broadened

        retrieved = self._enrich_with_metadata(retrieved)
        retrieved = self._apply_metadata_boost(retrieved, normalized)

        print(
            f"Retrieved {len(retrieved)} unique candidates."
        )

        return retrieved

    def _looks_weak(self, candidates: list[dict]) -> bool:

        if len(candidates) < 3:
            return True

        best_vector_score = max((self._vector_similarity(c.get("distance")) for c in candidates), default=0.0)

        return best_vector_score < 0.2

    @staticmethod
    def _vector_similarity(distance) -> float:

        if distance is None:
            return 0.0

        try:
            distance = float(distance)
        except (TypeError, ValueError):
            return 0.0

        if distance < 0:
            return 0.0

        return 1.0 / (1.0 + distance)

    def _gather_and_fuse(self, retrieval_query: str, normalized, top_k: int) -> list[dict]:

        vector_candidates = self._dedup(self._vector_search(normalized.normalized, retrieval_query, top_k))

        lexical_candidates: list[dict] = []
        exact_candidates: list[dict] = []

        if LEXICAL_SEARCH_ENABLED:

            query_texts = [normalized.normalized] + normalized.expansions

            for text in query_texts:
                lexical_candidates.extend(self._lexical_search(text, retrieval_query, top_k))

            for identifier in extract_identifiers(retrieval_query):
                exact_candidates.extend(self._exact_search(identifier, retrieval_query, top_k))

            if normalized.course_code:
                exact_candidates.extend(self._metadata_course_search(normalized.course_code, retrieval_query))

        lexical_candidates = self._dedup(lexical_candidates)
        exact_candidates = self._dedup(exact_candidates)

        fused = reciprocal_rank_fusion(
            exact_candidates,
            vector_candidates,
            lexical_candidates,
            key_fn=lambda candidate: (candidate.get("document_id"), candidate.get("chunk_id")),
        )

        merged = []

        for candidate, fusion_score in fused:
            candidate = dict(candidate)
            candidate["fusion_score"] = fusion_score
            merged.append(candidate)

        return merged

    def _vector_search(self, embed_text: str, retrieval_query: str, top_k: int) -> list[dict]:

        query_embedding = self.embedding_model.embed_query(embed_text)

        results = self.database.search(
            query_embedding=query_embedding,
            top_k=top_k,
        )

        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        distances = results.get("distances", [[]])[0]

        retrieved = []

        for document, metadata, distance in zip(documents, metadatas, distances):

            metadata = metadata or {}
            text = document if isinstance(document, str) else ""

            if not text.strip():
                continue

            document_name = metadata.get("document", "Unknown document")
            raw_chunk_id = metadata.get("chunk_id")

            retrieved.append(
                {
                    "text": text,
                    "document": document_name,
                    "document_id": document_id_from_filename(document_name),
                    "page": metadata.get("page"),
                    # Stringified so a chunk found via both the vector
                    # store and the lexical index (str chunk_id there,
                    # since FTS5 has no separate int column) fuses into
                    # one candidate instead of two near-duplicates.
                    "chunk_id": str(raw_chunk_id) if raw_chunk_id is not None else None,
                    "file_type": metadata.get("file_type"),
                    "distance": distance,
                    "retrieval_query": retrieval_query,
                }
            )

        return retrieved

    def _lexical_search(self, text: str, retrieval_query: str, top_k: int) -> list[dict]:

        return self._parse_lexical_rows(self.knowledge_database.search_lexical(text, top_k=top_k), retrieval_query)

    def _exact_search(self, identifier: str, retrieval_query: str, top_k: int) -> list[dict]:

        return self._parse_lexical_rows(self.knowledge_database.search_exact(identifier, top_k=top_k), retrieval_query)

    def _metadata_course_search(self, course_code: str, retrieval_query: str) -> list[dict]:
        """
        Document-level metadata match: a course code that identifies a
        document (e.g. only in its filename/metadata, never repeated in
        the chunk text itself) would otherwise be unreachable by
        text-based lexical/exact search alone -- confirmed by a real
        Phase 8 test case (a practice-assignment PDF whose body text
        never spells out its own course code). Bounded to a handful of
        that document's own chunks, not the whole document.
        """

        candidates = []

        for document_id in self.knowledge_database.find_document_ids_by_course(course_code):
            rows = self.knowledge_database.get_chunks_for_document(document_id, limit=5)
            candidates.extend(self._parse_lexical_rows(rows, retrieval_query))

        return candidates

    def _parse_lexical_rows(self, rows: list[dict], retrieval_query: str) -> list[dict]:

        parsed = []

        for row in rows:

            document = self.knowledge_database.get_document(row["document_id"])
            document_name = document.source if document is not None else row["document_id"]

            parsed.append(
                {
                    "text": row["text"],
                    "document": document_name,
                    "document_id": row["document_id"],
                    "page": row.get("page"),
                    "chunk_id": row.get("chunk_id"),
                    "file_type": None,
                    "distance": None,
                    "retrieval_query": retrieval_query,
                }
            )

        return parsed

    @staticmethod
    def _dedup(candidates: list[dict]) -> list[dict]:
        """Removes exact duplicate chunks -- protects downstream reranker/LLM from duplicated content."""

        unique = []
        seen = set()

        for candidate in candidates:

            key = (
                candidate.get("document"),
                candidate.get("page"),
                candidate.get("chunk_id"),
                candidate.get("text", "").strip(),
            )

            if key in seen:
                continue

            seen.add(key)
            unique.append(candidate)

        return unique

    def _enrich_with_metadata(self, candidates: list[dict]) -> list[dict]:
        """Attaches each candidate's own document metadata (course/type/authority/superseded) -- one registry read for the whole bounded candidate set, not per-chunk-in-corpus."""

        if not candidates:
            return candidates

        documents_by_id = {metadata.document_id: metadata for metadata in self.knowledge_database.list_documents()}

        for candidate in candidates:

            metadata = documents_by_id.get(candidate.get("document_id"))

            if metadata is None:
                candidate.setdefault("course", None)
                candidate.setdefault("document_type", None)
                candidate.setdefault("authority", None)
                candidate.setdefault("superseded", False)
                candidate.setdefault("title", None)
                continue

            candidate["course"] = metadata.course
            candidate["document_type"] = metadata.document_type
            candidate["authority"] = metadata.authority
            candidate["superseded"] = metadata.superseded
            candidate["title"] = metadata.title

        return candidates

    def _apply_metadata_boost(self, candidates: list[dict], normalized, top_k: int | None = None) -> list[dict]:
        """
        Soft boost, never a hard filter: when the query has a
        high-confidence course code, candidates from that course are
        moved ahead of others with the same fusion tier -- but nothing
        is ever excluded for not matching, since a wrong or absent
        deterministic guess must never eliminate the correct chunk.
        """

        cap = (top_k or self.top_k) * _FUSION_CANDIDATE_CAP_MULTIPLIER

        if not normalized.course_code:
            return candidates[:cap]

        matching = [c for c in candidates if c.get("course") == normalized.course_code]
        other = [c for c in candidates if c.get("course") != normalized.course_code]

        return (matching + other)[:cap]
