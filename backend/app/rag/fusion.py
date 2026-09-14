"""
Reciprocal Rank Fusion: merges candidate lists produced by independent
retrieval mechanisms (vector distance, BM25, exact-identifier lookup)
whose raw scores are not on comparable scales -- RRF only needs each
candidate's *rank* within its own list, which is exactly why it's the
standard fix for this instead of a hand-tuned weighted blend of
incompatible numbers.
"""

from ..config import HYBRID_FUSION_K


def reciprocal_rank_fusion(
    *ranked_lists: list[dict],
    key_fn,
    k: int = HYBRID_FUSION_K,
) -> list[tuple[dict, float]]:
    """
    `key_fn(item) -> hashable` identifies "the same candidate" across
    lists (e.g. a (document, page, chunk_id) tuple). A candidate that
    appears earlier in more lists accumulates a higher score
    (score += 1 / (k + rank) per list it appears in, 1-indexed rank).
    Exact-identifier hits are meant to be passed as their own
    highest-priority list (rank 1..N within it) -- they don't need a
    separate "pin" mechanism, since being rank-1 in even a short list
    already dominates the fused score for any reasonable k.

    Returns (item, fused_score) pairs sorted by fused_score descending.
    Never raises on an empty input -- an empty result is a valid, honest
    outcome (see the caller's insufficient-evidence handling).
    """

    scores: dict = {}
    items: dict = {}

    for ranked_list in ranked_lists:

        for rank, item in enumerate(ranked_list, start=1):

            item_key = key_fn(item)
            scores[item_key] = scores.get(item_key, 0.0) + 1.0 / (k + rank)
            items.setdefault(item_key, item)

    ordered_keys = sorted(items.keys(), key=lambda item_key: scores[item_key], reverse=True)

    return [(items[item_key], scores[item_key]) for item_key in ordered_keys]
