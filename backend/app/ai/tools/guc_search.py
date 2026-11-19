from .base import Tool


class GucSearchTool(Tool):
    """
    Wraps GucSourcesService.search() as a Tool: the current user's own CMS
    and student-portal data plus the public GUC website. Scoping lives in
    the service (user_id always comes from the authenticated request,
    never from the question text). Returns (hits, notes).
    """

    name = "guc_search"
    description = "Searches the current user's CMS and student-portal data and the public GUC website."
    citable = True
    deterministic = False

    def __init__(self, guc_service):
        self.guc_service = guc_service

    def execute(self, **kwargs) -> dict:
        user_id = kwargs.get("user_id")
        query = kwargs.get("query", "")
        vector = kwargs.get("query_vector")
        return {"success": True, "result": self.guc_service.search(user_id, query, query_vector=vector), "error": None}
