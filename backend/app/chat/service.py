from .database import ChatDatabase


class ChatService:

    def __init__(self):

        self.database = ChatDatabase()

    def create_chat(
        self,
        title: str = "New Chat",
        user_id: str | None = None,
    ):

        return self.database.create_chat(
            title=title,
            user_id=user_id,
        )

    def list_chats(self, user_id: str | None = None):

        return self.database.get_chats(user_id=user_id)

    def get_chat(
        self,
        chat_id: str,
        user_id: str | None = None,
    ):

        return self.database.get_chat(
            chat_id,
            user_id=user_id,
        )

    def add_user_message(
        self,
        chat_id: str,
        content: str,
    ):

        return self.database.add_message(
            chat_id=chat_id,
            role="user",
            content=content,
        )

    def add_assistant_message(
        self,
        chat_id: str,
        content: str,
        sources: list | None = None,
        verification: dict | None = None,
    ):

        return self.database.add_message(
            chat_id=chat_id,
            role="assistant",
            content=content,
            sources=sources,
            verification=verification,
        )

    def update_title(
        self,
        chat_id: str,
        title: str,
    ):

        self.database.update_title(
            chat_id=chat_id,
            title=title,
        )

    def delete_chat(
        self,
        chat_id: str,
        user_id: str | None = None,
    ):

        return self.database.delete_chat(
            chat_id,
            user_id=user_id,
        )

    def claim_orphaned_chats(self, user_id: str):

        return self.database.claim_orphaned_chats(user_id)

    def add_feedback(
        self,
        chat_id: str,
        message_id: int,
        rating: str,
        reason: str | None = None,
        comment: str | None = None,
    ):

        return self.database.add_feedback(
            chat_id=chat_id,
            message_id=message_id,
            rating=rating,
            reason=reason,
            comment=comment,
        )