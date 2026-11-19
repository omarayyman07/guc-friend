"""Request/response shapes for mail ingestion and the in-pipeline mail context."""

from datetime import datetime

from pydantic import BaseModel, Field

from ..personal_evidence import SourceHit

MAX_EMAILS_PER_BATCH = 20
MAX_BODY_CHARS = 50_000
MAX_ATTACHMENT_CHARS = 100_000
MAX_ATTACHMENTS_PER_EMAIL = 10


class IngestAttachment(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    text: str = Field(max_length=MAX_ATTACHMENT_CHARS)


class IngestEmail(BaseModel):
    external_id: str = Field(min_length=1, max_length=512)
    subject: str = Field(default="", max_length=1000)
    sender_name: str = Field(default="", max_length=255)
    sender_email: str = Field(default="", max_length=320)
    received_at: datetime
    body_text: str = Field(default="", max_length=MAX_BODY_CHARS)
    attachments: list[IngestAttachment] = Field(default_factory=list, max_length=MAX_ATTACHMENTS_PER_EMAIL)


class IngestBatch(BaseModel):
    emails: list[IngestEmail] = Field(min_length=1, max_length=MAX_EMAILS_PER_BATCH)


class MailContext(BaseModel):
    """What the orchestrator gets back from mail_search: a prompt block body + its citations."""

    context_text: str = ""
    citations: list[dict] = Field(default_factory=list)
    # Scored, labelled chunks behind context_text, so email can be merged
    # with CMS/portal/website hits under one budget (app/personal_evidence.py).
    hits: list[SourceHit] = Field(default_factory=list)
    # Characters of context_text that came from sources other than email
    # (CMS, portal, website). Documents make room for exactly this much,
    # so email-only evidence behaves as it did before GUC sources.
    non_email_chars: int = 0
