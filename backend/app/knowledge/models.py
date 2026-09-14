"""
Document identity, metadata, and relationships -- the typed vocabulary
Phase 8 adds on top of what used to be a bare filename string. Every
field is optional except document_id/title/source: unknown metadata
stays unknown (None), never guessed, per the project's explicit
grounding rule extended from documents to their own descriptions.
"""

from enum import Enum

from pydantic import BaseModel, Field


class DocumentMetadata(BaseModel):
    """
    One row of structured knowledge about a document. Faculty/department/
    program are included for extensibility (a future document that
    actually states them will get them filled in) but are None today --
    the real corpus has no such signal, and inventing a hierarchy neither
    field could honestly populate would be exactly the "fake metadata"
    this phase is told not to build.
    """

    document_id: str
    title: str
    document_type: str | None = None
    source: str

    faculty: str | None = None
    department: str | None = None
    program: str | None = None
    course: str | None = None

    semester: str | None = None
    academic_year: str | None = None

    publication_date: str | None = None
    effective_date: str | None = None
    expiration_date: str | None = None

    version: str | None = None
    language: str = "en"
    authority: str | None = None
    tags: list[str] = Field(default_factory=list)

    # Set by identity.compute_supersession() when a newer version of the
    # same document is detected -- not part of extraction itself.
    superseded: bool = False


class RelationshipType(str, Enum):

    SUPERSEDES = "supersedes"
    SUPERSEDED_BY = "superseded_by"


class Relationship(BaseModel):
    """
    One directed edge between two documents. Only supersession is ever
    populated this phase (see app/knowledge/identity.py) -- the type is
    an enum specifically so REFERENCES/APPLIES_TO/etc. can be added later
    without a schema change, not because they're populated now.
    """

    type: RelationshipType
    source_document_id: str
    target_document_id: str


class EvidenceItem(BaseModel):
    """
    The typed upgrade of the ad hoc chunk dicts that have always flowed
    through retrieve() -> rerank() -> build_context() -> verify() ->
    build_citations(). Extra fields here (document_id, authority,
    superseded) are additive -- document/page/chunk_id/text/rerank_score
    are exactly what already existed, so nothing downstream that reads a
    dict shape needs to change to keep working.
    """

    document_id: str | None = None
    document: str
    title: str | None = None
    source: str | None = None
    page: int | str | None = None
    section: str | None = None
    chunk_id: int | str | None = None
    document_type: str | None = None
    authority: str | None = None
    superseded: bool = False
    relevance: float = 0.0
    text: str


class EvidencePacket(BaseModel):
    """Bounded, structured evidence handed to generation/verification -- the typed sibling of build_context()'s existing dict return."""

    items: list[EvidenceItem] = Field(default_factory=list)
    context_text: str = ""
    conflicts: list[dict] = Field(default_factory=list)
