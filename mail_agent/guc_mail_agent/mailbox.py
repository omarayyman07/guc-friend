"""
Read-only access to the GUC Inbox over EWS (Exchange Web Services).

GUC hosts mail on its own Exchange Server 2019 (mail.guc.edu.eg); IMAP
and POP3 are closed from outside, EWS with NTLM is open. This adapter
exposes exactly two operations -- list Inbox item ids in a time range,
and fetch items by id -- so nothing in this agent can send, move,
delete, flag or mark mail. A test enforces that.

Retries are disabled (FailFast): a rejected password must surface at
once and stop the agent, never be retried into an account lockout.
"""

from dataclasses import dataclass, field
from datetime import datetime


class MailboxAuthError(RuntimeError):
    """GUC rejected the credentials. The agent stops signing in until setup is re-run."""


class MailboxError(RuntimeError):
    """Any other mailbox problem (network, server). Safe to retry next cycle."""


@dataclass
class MailboxItem:
    external_id: str
    subject: str
    sender_name: str
    sender_email: str
    received_at: datetime
    body_text: str
    attachments: list[tuple[str, bytes]] = field(default_factory=list)


_ATTACHMENT_SUFFIXES = (".pdf", ".docx")


class EwsMailbox:

    def __init__(self, mailbox_email: str, username: str, password: str, server: str = "mail.guc.edu.eg"):

        from exchangelib import DELEGATE, NTLM, Account, Configuration, Credentials
        from exchangelib.protocol import FailFast

        config = Configuration(
            server=server,
            credentials=Credentials(username=username, password=password),
            auth_type=NTLM,
            retry_policy=FailFast(),
        )

        self._account = _guard(
            lambda: Account(
                primary_smtp_address=mailbox_email, config=config, autodiscover=False, access_type=DELEGATE
            )
        )

    def list_ids(self, start: datetime, end: datetime) -> list[tuple[str, datetime]]:
        """(item id, received time) for Inbox items received in [start, end), oldest first."""

        from exchangelib import EWSDateTime

        def _query():
            query = (
                self._account.inbox.filter(
                    datetime_received__gte=EWSDateTime.from_datetime(start),
                    datetime_received__lt=EWSDateTime.from_datetime(end),
                )
                .only("id", "changekey", "datetime_received")
                .order_by("datetime_received")
            )
            return [(item.id, item.datetime_received) for item in query]

        return _guard(_query)

    def fetch(self, ids: list[str]) -> list[MailboxItem]:

        from exchangelib import FileAttachment

        def _fetch():
            items = []

            for item in self._account.fetch(ids=[(item_id, None) for item_id in ids]):

                if isinstance(item, Exception):
                    continue

                attachments = []

                for attachment in item.attachments or []:
                    name = (attachment.name or "").lower()
                    if isinstance(attachment, FileAttachment) and name.endswith(_ATTACHMENT_SUFFIXES):
                        attachments.append((attachment.name, attachment.content))

                sender = item.sender
                items.append(
                    MailboxItem(
                        external_id=item.id,
                        subject=item.subject or "",
                        sender_name=(sender.name if sender else "") or "",
                        sender_email=(sender.email_address if sender else "") or "",
                        received_at=item.datetime_received,
                        body_text=str(item.text_body or ""),
                        attachments=attachments,
                    )
                )

            return items

        return _guard(_fetch)


def _guard(operation):
    """Maps exchangelib errors to the agent's two outcomes: stop (auth) or retry later (anything else)."""

    from exchangelib.errors import ErrorAccessDenied, UnauthorizedError

    try:
        return operation()
    except (UnauthorizedError, ErrorAccessDenied) as error:
        raise MailboxAuthError(type(error).__name__) from None
    except Exception as error:
        raise MailboxError(type(error).__name__) from None
