"""
Deterministic metadata extraction. No LLM call, no guessing -- a field
this can't confidently infer from the filename/text stays None, per the
explicit "unknown metadata must remain unknown" rule. Deliberately
regex/keyword-based rather than model-assisted: the real corpus is
small and its metadata signals (course codes, semester/year, version
suffixes) are exactly the kind of thing a few well-scoped patterns catch
reliably, and this runs at ingestion time for every document, so it
being free (no Groq call) matters.
"""

import re

from .authority import authority_score, authority_tier
from .models import DocumentMetadata
from ..rag.normalization import normalize_course_code

_DOCUMENT_TYPE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "regulation": ("regulation", "regulations", "policy", "policies", "bylaw"),
    "syllabus": ("syllabus",),
    "schedule": ("schedule", "exam schedule", "makeup exam", "make up exam", "finals"),
    "announcement": ("announcement",),
    "assignment": ("assignment", "practice assignment", "solution", "exercise"),
}

_SEMESTER_RE = re.compile(r"\b(winter|summer|spring|fall)\s*[_\- ]?\s*(\d{4})\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(20\d{2})\b")
# Same underscore-boundary issue as COURSE_CODE_RE -- real filenames put
# version suffixes right after an underscore ("..._V1.2.pdf"), where a
# plain \b fails to match.
_VERSION_RE = re.compile(r"(?<![A-Za-z0-9])V\s?(\d+(?:\.\d+)?)(?!\d)", re.IGNORECASE)


def classify_document_type(filename: str, text_sample: str) -> str | None:

    haystack = f"{filename} {text_sample[:500]}".lower()

    for document_type, keywords in _DOCUMENT_TYPE_KEYWORDS.items():
        if any(keyword in haystack for keyword in keywords):
            return document_type

    return None


# Document types where the body naming one course means the document
# genuinely IS about that course. A schedule/regulation/announcement
# typically covers many courses -- the first course-code-shaped token
# found in its body is not a real signal of "the document's course."
# Found empirically during Phase 8 implementation: a general multi-course
# exam schedule PDF returned an arbitrary, wrong course code from
# incidental body text before this restriction was added.
_COURSE_SPECIFIC_TYPES = frozenset({"syllabus", "assignment"})


def extract_course(filename: str, text_sample: str, document_type: str | None = None) -> str | None:
    """
    The filename is the highest-confidence signal -- a course code
    literally in the filename means the document is almost certainly
    about that course, regardless of type. Falling back to body-text
    extraction is only trustworthy for genuinely course-specific
    document types.
    """

    from_filename = normalize_course_code(filename)

    if from_filename:
        return from_filename

    if document_type in _COURSE_SPECIFIC_TYPES:
        return normalize_course_code(text_sample[:1000])

    return None


def extract_semester_year(filename: str, text_sample: str) -> tuple[str | None, str | None]:

    haystack = f"{filename} {text_sample[:500]}"
    match = _SEMESTER_RE.search(haystack)

    if match:
        return match.group(1).capitalize(), match.group(2)

    year_match = _YEAR_RE.search(filename)

    return None, (year_match.group(1) if year_match else None)


def extract_version(filename: str) -> str | None:

    match = _VERSION_RE.search(filename)

    return f"V{match.group(1)}" if match else None


def derive_title(filename: str) -> str:
    """A readable title from the filename -- extension stripped, underscores normalized. Never invents a title beyond what the filename says."""

    from pathlib import Path

    stem = Path(filename).stem

    return re.sub(r"[_]+", " ", stem).strip()


def extract_metadata(document_id: str, filename: str, text_sample: str) -> DocumentMetadata:
    """
    The one entry point ingestion calls. `text_sample` should be the
    first page or so of extracted text -- enough for keyword/regex
    matching without scanning the whole document on every ingest.
    """

    document_type = classify_document_type(filename, text_sample)
    course = extract_course(filename, text_sample, document_type)
    semester, academic_year = extract_semester_year(filename, text_sample)
    version = extract_version(filename)

    tags = [tag for tag in (course, document_type) if tag]

    return DocumentMetadata(
        document_id=document_id,
        title=derive_title(filename),
        document_type=document_type,
        source=filename,
        course=course,
        semester=semester,
        academic_year=academic_year,
        version=version,
        authority=authority_tier(document_type) if document_type else None,
        tags=tags,
    )


__all__ = [
    "extract_metadata",
    "classify_document_type",
    "extract_course",
    "extract_semester_year",
    "extract_version",
    "derive_title",
    "authority_score",
]
