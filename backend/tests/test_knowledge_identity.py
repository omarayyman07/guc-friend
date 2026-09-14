"""
Document identity + version supersession. compute_supersession() must
never invent a relationship without real evidence -- a group of
distinctly-named documents produces zero relationships, even if their
filenames superficially look version-suffixed (this is the honest
correction found during Phase 8 implementation: the real corpus's
"V1.1"/"V1.2"-looking filenames turned out to belong to genuinely
different documents, not two versions of the same one).
"""

from app.knowledge.identity import (
    compute_supersession,
    document_id_from_filename,
    normalized_base_title,
    superseded_document_ids,
)
from app.knowledge.models import DocumentMetadata


def _metadata(document_id, source, version=None):
    return DocumentMetadata(document_id=document_id, title=source, source=source, version=version)


def test_document_id_is_a_stable_readable_slug():
    assert document_id_from_filename("MATH301_Winter2025.pdf") == "math301-winter2025-pdf"
    assert document_id_from_filename("Remarking regulations (2).pdf") == "remarking-regulations-2-pdf"


def test_document_id_never_empty():
    assert document_id_from_filename("") == "document"
    assert document_id_from_filename("###") == "document"


def test_normalized_base_title_strips_version_suffix():
    assert normalized_base_title("Course Schedule V1.1.pdf") == normalized_base_title("Course Schedule V1.2.pdf")


def test_normalized_base_title_strips_trailing_paren_number():
    assert normalized_base_title("Remarking regulations (2).pdf") == normalized_base_title("Remarking regulations.pdf")


def test_normalized_base_title_does_not_merge_genuinely_different_documents():
    """The real corpus's actual case: superficially similar filenames that are NOT the same document."""

    architecture = normalized_base_title("Architecture Make up exam schedule for spring courses Sep 2026_1.1.pdf")
    general = normalized_base_title("Make up exams schedule for Spring courses_Sep 2026_V1.2.pdf")

    assert architecture != general


def test_sequence_numbered_course_material_is_not_treated_as_versions():
    """Real CMS corpus: "Lecture 1" and "Lecture 9" are distinct documents, not two versions of one."""

    assert normalized_base_title("COMM401_1 - Lecture 1.pdf") != normalized_base_title("COMM401_1 - Lecture 9.pdf")
    assert normalized_base_title("CSEN403_3 - Practice Assignment 2.pdf") != normalized_base_title(
        "CSEN403_3 - Practice Assignment 3.pdf"
    )


def test_sequence_numbered_course_material_produces_no_supersession():
    lecture_one = _metadata("lec-1", "COMM401_1 - Lecture 1.pdf")
    lecture_nine = _metadata("lec-9", "COMM401_1 - Lecture 9.pdf")

    assert compute_supersession([lecture_one, lecture_nine]) == []


def test_compute_supersession_links_same_document_different_versions():
    old = _metadata("doc-v1", "Course Schedule V1.1.pdf", version="V1.1")
    new = _metadata("doc-v2", "Course Schedule V1.2.pdf", version="V1.2")

    relationships = compute_supersession([old, new])

    assert len(relationships) == 2
    ids = superseded_document_ids(relationships)
    assert ids == {"doc-v1"}


def test_compute_supersession_produces_nothing_for_a_single_document():
    solo = _metadata("solo", "Solo Document.pdf")

    assert compute_supersession([solo]) == []


def test_compute_supersession_produces_nothing_for_genuinely_different_documents():
    """Real corpus: version-suffix-shaped filenames that are actually distinct documents must not be linked."""

    architecture = _metadata("arch", "Architecture Make up exam schedule for spring courses Sep 2026_1.1.pdf")
    general = _metadata("general", "Make up exams schedule for Spring courses_Sep 2026_V1.2.pdf")

    assert compute_supersession([architecture, general]) == []


def test_superseded_document_ids_empty_for_no_relationships():
    assert superseded_document_ids([]) == set()
