from .base import Tool


class KnowledgeSearchTool(Tool):
    """
    Wraps the existing retriever + reranker as a tool. This doesn't
    change retrieval behavior at all -- it's the same
    Retriever/Reranker the orchestrator always used, just exposed
    through the uniform Tool interface so the architecture has one
    consistent way to invoke "go find evidence," not a special case.

    Returns raw reranked documents, not formatted context -- context
    construction (structuring, conflict detection, and injecting any
    other tools' evidence) stays a separate orchestrator-level concern.
    """

    name = "knowledge_search"
    description = (
        "Searches the GUC knowledge base for information relevant to "
        "a question and returns reranked evidence chunks."
    )
    citable = True  # results are shown to the user as document/page sources

    def __init__(self, retriever, reranker, rerank_top_k: int):
        self.retriever = retriever
        self.reranker = reranker
        self.rerank_top_k = rerank_top_k

    def execute(self, **kwargs) -> dict:

        query = kwargs.get("query", "")
        history = kwargs.get("history", [])
        resolved_query = kwargs.get("resolved_query")

        try:
            candidates = self.retriever.retrieve(query=query, history=history, resolved_query=resolved_query)
        except Exception as error:
            return {"success": False, "result": None, "error": str(error)}

        if not candidates:
            return {
                "success": True,
                "result": {"documents": [], "candidate_count": 0},
                "error": None,
            }

        rerank_query = candidates[0].get("retrieval_query") or query

        documents = self.reranker.rerank(
            query=rerank_query,
            documents=candidates,
            top_k=self.rerank_top_k,
        )

        return {
            "success": True,
            "result": {
                "documents": documents,
                "candidate_count": len(candidates),
            },
            "error": None,
        }
