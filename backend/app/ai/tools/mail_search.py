from .base import Tool
from ...mail.models import MailContext


class MailSearchTool(Tool):
    """
    Wraps MailService.search() as a Tool so the user's synced GUC email
    goes through the same registered/observable/allowlisted path as
    every other tool. Scoping lives in MailService: the search runs
    over the given user_id's chunks only, and user_id always comes from
    the authenticated request, never from the question text.

    Citable: an answer drawn from an email cites it ("Email · subject ·
    date"), unlike memory.
    """

    name = "mail_search"
    description = "Searches the current user's own synced GUC email inbox for content relevant to their question."
    citable = True
    deterministic = False

    def __init__(self, mail_service):
        self.mail_service = mail_service

    def execute(self, **kwargs) -> dict:

        user_id = kwargs.get("user_id")
        query = kwargs.get("query", "")

        if not user_id:
            return {"success": True, "result": MailContext(), "error": None}

        vector = kwargs.get("query_vector")

        return {"success": True, "result": self.mail_service.search(user_id, query, query_vector=vector), "error": None}
