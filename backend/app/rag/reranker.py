import math
import re

from ..config import MAX_CHUNKS_PER_DOCUMENT_FRACTION
from ..knowledge.authority import authority_score
from .normalization import is_historical_query, normalize_course_code


class Reranker:

    # Small, additive terms layered on top of the original, proven
    # 0.45/0.35/0.15/0.05 formula -- not a rewrite of it. Authority adds
    # at most this much; a superseded document (and no explicit
    # historical intent in the query) is dampened by this factor, never
    # excluded outright.
    AUTHORITY_BONUS_WEIGHT = 0.05
    SUPERSEDED_PENALTY = 0.6

    # Deliberately larger than a single keyword_score contribution
    # (0.35 max): a confirmed metadata course match (extracted once, at
    # ingestion time, from the document's own filename/identity) is a
    # stronger signal than incidental keyword overlap. Found necessary
    # empirically during Phase 8 implementation -- a course's own
    # assignment document, whose body text never repeats its course
    # code, was otherwise consistently outranked in reranking (though
    # still fused in as a candidate) by unrelated schedule documents
    # that happen to list that course code many times in a table.
    METADATA_COURSE_MATCH_BONUS = 0.5

    STOP_WORDS = {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "give",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "me",
        "of",
        "on",
        "or",
        "please",
        "tell",
        "that",
        "the",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
        "would",
        "you",
        "your",
    }

    def __init__(self):

        print("Initializing reranker...")
        print("Reranker ready.")

    def _tokenize(
        self,
        text: str,
    ) -> list[str]:

        return re.findall(
            r"\b[a-zA-Z0-9]+(?:['-][a-zA-Z0-9]+)*\b",
            text.lower(),
        )

    def _meaningful_words(
        self,
        text: str,
    ) -> set[str]:

        return {
            word
            for word in self._tokenize(text)
            if (
                word not in self.STOP_WORDS
                and len(word) > 1
            )
        }

    def _keyword_score(
        self,
        query: str,
        text: str,
    ) -> float:

        query_words = (
            self._meaningful_words(query)
        )

        text_words = (
            self._meaningful_words(text)
        )

        if not query_words:
            return 0.0

        matches = query_words.intersection(
            text_words
        )

        return len(matches) / len(query_words)

    def _phrase_score(
        self,
        query: str,
        text: str,
    ) -> float:

        query_tokens = self._tokenize(
            query
        )

        text_normalized = " ".join(
            self._tokenize(text)
        )

        if not query_tokens:
            return 0.0

        query_normalized = " ".join(
            query_tokens
        )

        if query_normalized in text_normalized:
            return 1.0

        if len(query_tokens) < 2:
            return 0.0

        matched = 0
        total = len(query_tokens) - 1

        for i in range(total):

            phrase = (
                f"{query_tokens[i]} "
                f"{query_tokens[i + 1]}"
            )

            if phrase in text_normalized:
                matched += 1

        return matched / total

    def _document_score(
        self,
        query: str,
        document: str,
    ) -> float:

        query_words = (
            self._meaningful_words(query)
        )

        document_words = (
            self._meaningful_words(document)
        )

        if not query_words:
            return 0.0

        matches = query_words.intersection(
            document_words
        )

        return min(
            len(matches) / len(query_words),
            1.0,
        )

    def _vector_score(
        self,
        distance,
    ) -> float:

        if distance is None:
            return 0.0

        try:
            distance = float(distance)
        except (
            TypeError,
            ValueError,
        ):
            return 0.0

        if distance < 0:
            return 0.0

        return 1.0 / (
            1.0 + distance
        )

    def _authority_bonus(
        self,
        document: dict,
    ) -> float:

        return self.AUTHORITY_BONUS_WEIGHT * authority_score(document.get("document_type"))

    def _metadata_match_bonus(
        self,
        document: dict,
        query_course_code: str | None,
    ) -> float:
        """A soft boost, not a filter: only ever adds score for a confirmed match; never subtracts for a mismatch or missing metadata."""

        if query_course_code and document.get("course") == query_course_code:
            return self.METADATA_COURSE_MATCH_BONUS

        return 0.0

    def _temporal_multiplier(
        self,
        document: dict,
        query: str,
    ) -> float:
        """1.0 for a current document, or a superseded one when the query is explicitly historical; a soft, non-excluding penalty otherwise."""

        if not document.get("superseded"):
            return 1.0

        if is_historical_query(query):
            return 1.0

        return self.SUPERSEDED_PENALTY

    def _apply_diversity_cap(
        self,
        documents: list[dict],
        top_k: int,
    ) -> list[dict]:
        """
        No single document may occupy more than
        MAX_CHUNKS_PER_DOCUMENT_FRACTION of the final top_k -- so a
        multi-document question isn't accidentally dominated by one
        source with many well-scoring chunks. Never shrinks the result
        below what's available: if there aren't enough other documents
        to fill top_k, the cap is backfilled rather than leaving slots
        empty.
        """

        max_per_document = max(1, math.ceil(top_k * MAX_CHUNKS_PER_DOCUMENT_FRACTION))

        counts: dict = {}
        selected = []
        overflow = []

        for document in documents:

            name = document.get("document")

            if counts.get(name, 0) < max_per_document:
                selected.append(document)
                counts[name] = counts.get(name, 0) + 1
            else:
                overflow.append(document)

            if len(selected) >= top_k:
                break

        if len(selected) < top_k:
            selected.extend(overflow[: top_k - len(selected)])

        return selected[:top_k]

    def rerank(
        self,
        query: str,
        documents: list[dict],
        top_k: int = 5,
    ) -> list[dict]:

        if not documents:
            return []

        query_course_code = normalize_course_code(query)

        for document in documents:

            text = document.get(
                "text",
                "",
            )

            document_name = document.get(
                "document",
                "",
            )

            vector_score = (
                self._vector_score(
                    document.get(
                        "distance"
                    )
                )
            )

            keyword_score = (
                self._keyword_score(
                    query,
                    text,
                )
            )

            phrase_score = (
                self._phrase_score(
                    query,
                    text,
                )
            )

            document_score = (
                self._document_score(
                    query,
                    document_name,
                )
            )

            document[
                "vector_score"
            ] = vector_score

            document[
                "keyword_score"
            ] = keyword_score

            document[
                "phrase_score"
            ] = phrase_score

            document[
                "document_score"
            ] = document_score

            base_score = (
                0.45 * vector_score
                + 0.35 * keyword_score
                + 0.15 * phrase_score
                + 0.05 * document_score
            )

            authority_bonus = self._authority_bonus(document)
            metadata_match_bonus = self._metadata_match_bonus(document, query_course_code)
            temporal_multiplier = self._temporal_multiplier(document, query)

            document["authority_bonus"] = authority_bonus
            document["metadata_match_bonus"] = metadata_match_bonus
            document["temporal_multiplier"] = temporal_multiplier

            document[
                "rerank_score"
            ] = (base_score + authority_bonus + metadata_match_bonus) * temporal_multiplier

        documents.sort(
            key=lambda item: item[
                "rerank_score"
            ],
            reverse=True,
        )

        return self._apply_diversity_cap(documents, top_k)