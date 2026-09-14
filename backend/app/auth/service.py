from .database import UserDatabase
from .models import UserPublic
from .security import create_access_token, hash_password, verify_password
from .. import config
from ..chat.database import ChatDatabase
from ..observability.logging import get_logger

logger = get_logger("auth")


def _to_public(row: dict) -> UserPublic:

    return UserPublic(id=row["id"], email=row["email"], role=row["role"], created_at=row["created_at"])


class AuthService:
    """
    The one interface routes talk to for registration/login. Wraps
    UserDatabase + password hashing + token issuance, and -- on the
    very first registration ever -- claims any pre-auth chats (created
    before this system existed) so today's development data doesn't
    become permanently orphaned.
    """

    def __init__(self, database: UserDatabase | None = None, chat_database: ChatDatabase | None = None):
        self.database = database or UserDatabase()
        self.chat_database = chat_database or ChatDatabase()

    def register(self, email: str, password: str, invite_code: str | None = None) -> UserPublic:

        # Read through the module so a deployment (or a test) can change
        # the allowlist without this import being frozen at import time.
        allowed_codes = config.REGISTRATION_INVITE_CODES

        if allowed_codes and (invite_code or "").strip() not in allowed_codes:
            logger.info("registration_rejected_invite_code")
            raise ValueError("That invite code isn't valid.")

        was_first_user = self.database.count_users() == 0

        row = self.database.create_user(email=email, password_hash=hash_password(password))

        if was_first_user:
            claimed = self.chat_database.claim_orphaned_chats(row["id"])
            logger.info("orphaned_chats_claimed", extra={"user_id": row["id"], "count": claimed})

        logger.info("user_registered", extra={"user_id": row["id"]})

        return _to_public(row)

    def authenticate(self, email: str, password: str) -> UserPublic | None:

        row = self.database.get_user_by_email(email)

        if row is None:
            return None

        if not verify_password(password, row["password_hash"]):
            return None

        return _to_public(row)

    def issue_token(self, user: UserPublic) -> str:

        return create_access_token(user_id=user.id, email=user.email, role=user.role)

    def get_user(self, user_id: str) -> UserPublic | None:

        row = self.database.get_user_by_id(user_id)

        return _to_public(row) if row is not None else None
