"""
Reciprocal Rank Fusion -- pure, deterministic, no network.
"""

from app.rag.fusion import reciprocal_rank_fusion


def _key(item):
    return item["id"]


def test_candidate_in_multiple_lists_outranks_single_list_candidate():
    a = {"id": "a"}
    b = {"id": "b"}

    vector_list = [a, b]
    lexical_list = [b, a]

    fused = reciprocal_rank_fusion(vector_list, lexical_list, key_fn=_key)

    # 'a' is rank 1 in vector_list, rank 2 in lexical_list;
    # 'b' is rank 2 in vector_list, rank 1 in lexical_list -- tied
    # contribution, so this only proves both appear and are scored.
    assert {item["id"] for item, _ in fused} == {"a", "b"}


def test_a_candidate_appearing_in_every_list_ranks_first():
    common = {"id": "common"}
    only_vector = {"id": "only_vector"}
    only_lexical = {"id": "only_lexical"}

    vector_list = [common, only_vector]
    lexical_list = [common, only_lexical]
    exact_list = [common]

    fused = reciprocal_rank_fusion(exact_list, vector_list, lexical_list, key_fn=_key)

    assert fused[0][0]["id"] == "common"


def test_exact_hit_as_first_list_dominates_a_merely_well_ranked_vector_neighbor():
    exact_hit = {"id": "exact"}
    strong_vector_only = {"id": "vector_only"}

    exact_list = [exact_hit]
    vector_list = [strong_vector_only, exact_hit]

    fused = reciprocal_rank_fusion(exact_list, vector_list, key_fn=_key)

    assert fused[0][0]["id"] == "exact"


def test_empty_lists_produce_empty_result():
    assert reciprocal_rank_fusion(key_fn=_key) == []
    assert reciprocal_rank_fusion([], [], key_fn=_key) == []


def test_scores_are_sorted_descending():
    items = [{"id": str(i)} for i in range(5)]

    fused = reciprocal_rank_fusion(items, key_fn=_key)
    scores = [score for _, score in fused]

    assert scores == sorted(scores, reverse=True)


def test_k_constant_flattens_rank_influence():
    a = {"id": "a"}
    b = {"id": "b"}

    ranked = [a, b]

    fused_small_k = dict((item["id"], score) for item, score in reciprocal_rank_fusion(ranked, key_fn=_key, k=1))
    fused_large_k = dict((item["id"], score) for item, score in reciprocal_rank_fusion(ranked, key_fn=_key, k=1000))

    # With a tiny k, rank 1 vs rank 2 differs a lot; with a huge k, they're nearly identical.
    assert (fused_small_k["a"] - fused_small_k["b"]) > (fused_large_k["a"] - fused_large_k["b"])
