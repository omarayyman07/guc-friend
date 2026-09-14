"""
Deterministic metadata extraction -- no network, no LLM. The core rule
under test throughout: a field extraction can't confidently determine
stays None, never guessed.
"""

from app.knowledge.metadata import (
    classify_document_type,
    extract_course,
    extract_metadata,
    extract_semester_year,
    extract_version,
)


def test_classifies_regulation_documents():
    assert classify_document_type("Remarking regulations (2).pdf", "") == "regulation"


def test_classifies_syllabus_documents():
    assert classify_document_type("MATH301_Winter2025.pdf", "MATH 301 SYLLABUS Winter 2025") == "syllabus"


def test_classifies_schedule_documents():
    assert classify_document_type("Make up exams schedule for Spring courses_Sep 2026_V1.2.pdf", "") == "schedule"


def test_classifies_assignment_documents():
    assert classify_document_type("Practice Assignment 8 Solution.pdf", "") == "assignment"


def test_unknown_document_type_stays_none():
    assert classify_document_type("random_file_name.pdf", "no useful keywords here at all") is None


def test_extracts_course_code_from_filename():
    assert extract_course("MATH301_Winter2025.pdf", "") == "MATH 301"


def test_extracts_course_code_with_space_variant_for_course_specific_type():
    assert extract_course("some_file.pdf", "This covers CSEN 202 topics.", "syllabus") == "CSEN 202"


def test_no_course_code_stays_none():
    assert extract_course("Remarking regulations (2).pdf", "no course mentioned here") is None


def test_body_text_course_ignored_for_non_course_specific_document_type():
    """
    A multi-course document (e.g. a general exam schedule) must not have
    a course code extracted just because one happens to appear in its
    body -- found empirically: a real schedule PDF returned an
    arbitrary, wrong course code before this restriction existed.
    """

    assert extract_course("General Schedule.pdf", "Includes CSEN 202 and MATH 301 among others.", "schedule") is None


def test_body_text_course_ignored_when_document_type_unknown():
    assert extract_course("some_file.pdf", "This covers CSEN 202 topics.") is None


def test_extracts_semester_and_year():
    semester, year = extract_semester_year("MATH301_Winter2025.pdf", "MATH 301 SYLLABUS Winter 2025")
    assert semester == "Winter"
    assert year == "2025"


def test_extracts_year_only_when_no_semester_word():
    semester, year = extract_semester_year("Some Schedule Sep 2026.pdf", "")
    assert semester is None
    assert year == "2026"


def test_no_semester_or_year_stays_none():
    semester, year = extract_semester_year("Remarking regulations (2).pdf", "no date info")
    assert semester is None
    assert year is None


def test_extracts_version_suffix():
    assert extract_version("Make up exams schedule for Spring courses_Sep 2026_V1.2.pdf") == "V1.2"


def test_no_version_stays_none():
    assert extract_version("Remarking regulations (2).pdf") is None


def test_extract_metadata_full_record_never_guesses_faculty_or_department():
    metadata = extract_metadata(
        document_id="math301-winter2025",
        filename="MATH301_Winter2025.pdf",
        text_sample="MATH 301 SYLLABUS Winter 2025\nCourse Code: MATH 301",
    )

    assert metadata.document_id == "math301-winter2025"
    assert metadata.document_type == "syllabus"
    assert metadata.course == "MATH 301"
    assert metadata.semester == "Winter"
    assert metadata.academic_year == "2025"
    assert metadata.authority == "syllabus"
    assert metadata.faculty is None
    assert metadata.department is None
    assert metadata.program is None
    assert metadata.superseded is False


def test_extract_metadata_on_unclassifiable_document_leaves_type_and_authority_none():
    metadata = extract_metadata(
        document_id="mystery-doc",
        filename="mystery_document.pdf",
        text_sample="Nothing identifiable in here.",
    )

    assert metadata.document_type is None
    assert metadata.authority is None
    assert metadata.course is None
