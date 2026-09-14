from .base import Tool
from ...memory.models import MemoryContext


class MemorySearchTool(Tool):
    """
    Wraps MemoryService.retrieve() as a Tool so memory participates in
    the same registered/observable/allowlisted execution path as every
    other tool. Doesn't change Phase 3's behavior at all -- isolation,
    semantic retrieval, confidence floor, and dedup/conflict resolution
    all still live entirely in MemoryService; this is purely an
    adapter to the Tool interface.

    Not citable: a memory informs how the answer is worded, but isn't
    surfaced to the user as a source the way a document or a
    calculation is (matches current /ask behavior, where memories never
    appear in `sources`).
    """

    name = "memory_search"
    description = (
        "Retrieves durable facts remembered about this specific user "
        "(from past conversations) that are relevant to their current "
        "question -- e.g. their major, a course they're taking."
    )
    citable = False
    deterministic = False  # semantic similarity search, not exact-match retrieval

    def __init__(self, memory_service):
        self.memory_service = memory_service

    def execute(self, **kwargs) -> dict:

        user_id = kwargs.get("user_id")
        query = kwargs.get("query", "")
        log_extra = kwargs.get("log_extra")

        if not user_id:
            return {"success": True, "result": MemoryContext(), "error": None}

        context = self.memory_service.retrieve(user_id, query, log_extra)

        return {"success": True, "result": context, "error": None}
