"""
Document identity and the one document relationship this phase actually
populates: version supersession. Every real file in the corpus is
already uniquely named, so document_id is a stable, human-debuggable
slug of the filename -- not a hash, which would trade readability for
no real benefit here.
"""

import re
from collections import defaultdict
from pathlib import Path

from .models import DocumentMetadata, Relationship, RelationshipType

_SLUG_RE = re.compile(r"[^a-z0-9]+")
# Same underscore-boundary issue as app/rag/normalization.py's
# COURSE_CODE_RE: real filenames put "V1.2" right after an underscore,
# where \b silently fails to match (underscore is a \w character).
_VERSION_SUFFIX_RE = re.compile(r"(?<![A-Za-z0-9])v\s?\d+(?:\.\d+)?(?!\d)", re.IGNORECASE)
_PAREN_NUMBER_RE = re.compile(r"\(\d+\)")
# A trailing *decimal* ("_1.1", "_2.0") is a version suffix, as the real
# corpus's "..._Sep 2026_1.1.pdf" shows. A trailing *bare integer* is not:
# in course material it is overwhelmingly a sequence index ("Lecture 1",
# "Sheet 3", "Practice Assignment 2"), and stripping it collapsed every
# lecture of a course into one supersession group -- silently flagging 68
# distinct documents as outdated, which the reranker then down-ranked.
_TRAILING_NUMBER_RE = re.compile(r"[_\-\s]\d+\.\d+$")


def document_id_from_filename(filename: str) -> str:

    slug = _SLUG_RE.sub("-", filename.lower()).strip("-")

    return slug or "document"


def normalized_base_title(filename: str) -> str:
    """
    Strips version-suffix noise (V1.2, trailing (2), a bare trailing
    number) so two filenames that are "the same document, different
    version" collapse to the same key. Deliberately conservative: it
    only strips a *trailing* version-shaped token, never a word from the
    middle of the title, so two genuinely different documents that both
    happen to mention a version-like substring elsewhere are not
    accidentally merged.
    """

    name = Path(filename).stem
    name = _VERSION_SUFFIX_RE.sub("", name)
    name = _PAREN_NUMBER_RE.sub("", name)
    name = _TRAILING_NUMBER_RE.sub("", name)
    name = re.sub(r"[_\-\s]+", " ", name).strip().lower()

    return name


def _version_sort_key(metadata: DocumentMetadata) -> tuple[float, str]:

    version_value = 0.0

    if metadata.version:
        try:
            version_value = float(metadata.version.lstrip("Vv"))
        except ValueError:
            version_value = 0.0

    return (version_value, metadata.source)


def compute_supersession(all_metadata: list[DocumentMetadata]) -> list[Relationship]:
    """
    Groups documents by normalized base title; within a group of 2+,
    the highest-version (or, with no version info, lexicographically
    last -- a documented, honest tiebreak, not a guess) document
    supersedes every other member of the group. A group of size 1 -- the
    normal case today, since the real corpus has no two files that are
    actually the same document at different versions -- produces no
    relationship at all. This is correct, not a bug: no relationship
    should ever be invented without real evidence for it.
    """

    groups: dict[str, list[DocumentMetadata]] = defaultdict(list)

    for metadata in all_metadata:
        groups[normalized_base_title(metadata.source)].append(metadata)

    relationships: list[Relationship] = []

    for group in groups.values():

        if len(group) < 2:
            continue

        ordered = sorted(group, key=_version_sort_key)
        latest = ordered[-1]

        for older in ordered[:-1]:

            relationships.append(
                Relationship(
                    type=RelationshipType.SUPERSEDES,
                    source_document_id=latest.document_id,
                    target_document_id=older.document_id,
                )
            )

            relationships.append(
                Relationship(
                    type=RelationshipType.SUPERSEDED_BY,
                    source_document_id=older.document_id,
                    target_document_id=latest.document_id,
                )
            )

    return relationships


def superseded_document_ids(relationships: list[Relationship]) -> set[str]:
    """Every document_id that is the *older* side of a supersession -- what ingestion marks superseded=True."""

    return {
        relationship.source_document_id
        for relationship in relationships
        if relationship.type == RelationshipType.SUPERSEDED_BY
    }
