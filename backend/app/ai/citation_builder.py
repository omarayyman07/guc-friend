def build_citations(documents: list[dict]) -> list[dict]:
    """
    Build deduplicated, structured citations from reranked chunks.

    A citation only ever exists because it corresponds to a real
    retrieved chunk -- this function never invents one.
    """

    seen = set()
    citations = []

    for document in documents:

        key = (
            document["document"],
            document["page"],
        )

        if key in seen:
            continue

        seen.add(key)

        citations.append(
            {
                "document": document["document"],
                "page": document["page"],
                "chunk_id": document.get("chunk_id"),
                "relevance": round(
                    document.get("rerank_score", 0.0),
                    4,
                ),
            }
        )

    return citations
