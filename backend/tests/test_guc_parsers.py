"""Parsers for CMS and student-portal pages, against anonymised real page copies."""

from pathlib import Path

import pytest

from app.guc_sources.parsers import (
    CmsCoursePage,
    aspnet_form_fields,
    parse_attendance,
    parse_cms_course_page,
    parse_cms_courses,
    parse_course_grades,
    parse_exam_seats,
    parse_grade_course_options,
    parse_grades_overview,
    parse_notifications,
    parse_redirect_token,
    parse_registered_courses,
    parse_schedule,
)

FIXTURES = Path(__file__).parent / "fixtures" / "guc"


def page(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_parse_cms_courses_finds_all_sidebar_courses():
    courses = parse_cms_courses(page("cms_course.html"))
    assert len(courses) == 7
    database = next(c for c in courses if c.course_id == 126)
    assert (database.season_id, database.code) == (70, "CSEN 501")
    assert {c.code for c in courses} >= {"MATH 501", "CSEN 503", "RPW 401"}


def test_parse_cms_course_page_title():
    assert parse_cms_course_page(page("cms_course.html")).title == "Data Base I"


def test_parse_cms_course_page_files():
    files = parse_cms_course_page(page("cms_course.html")).files
    assert len(files) == 69
    first = files[0]
    assert first.title == "Lecture 10 - Functional Dependencies"
    assert first.type_label == "Lecture slides"
    assert first.week == "2026-11-21"
    assert first.path.startswith("/Uploads/70/126/")
    assert first.path.endswith(".pdf")
    assert len({f.path for f in files}) == 69


def test_parse_cms_course_page_announcement():
    text = parse_cms_course_page(page("cms_course.html")).announcement_text
    assert "Milestone 2" in text
    assert "November 19" in text
    # per-week announcements are included too
    assert "Sample midterm exam 2023 solution uploaded" in text


def test_parse_notifications_full_body():
    items = parse_notifications(page("portal_notifications.html"))
    assert len(items) == 100
    quiz = items[0]
    assert quiz.kind == "notification"
    assert quiz.course_code == "CSEN 502"
    assert quiz.item_date == "2026-11-18"
    assert "Quiz 7" in quiz.title
    assert "PDA design" in quiz.text
    assert "Staff Member E" in quiz.text


def test_parse_schedule_days():
    items = parse_schedule(page("portal_schedule.html"))
    days = [i for i in items if i.title.startswith("Schedule:")]
    assert len(days) >= 6
    saturday = next(i for i in days if "Saturday" in i.title)
    assert "MATH 501" in saturday.text
    assert "C5.205" in saturday.text
    assert "First Period" in saturday.text
    assert any("8:15" in i.text for i in items)


def test_parse_grades_overview():
    items = parse_grades_overview(page("portal_grades.html"))
    assert len(items) == 4
    assert all(i.kind == "grades" for i in items)
    assert any(i.course_code == "MATH 501" and "Midterm" in i.text for i in items)


def test_parse_grade_course_options():
    options = parse_grade_course_options(page("portal_grades.html"))
    assert len(options) == 7
    assert all(value for value, _ in options)
    assert any("CSEN501" in label for _, label in options)


def test_parse_course_grades():
    items = parse_course_grades(page("portal_grades_course.html"), "CSEN501 Data Base I")
    assert len(items) == 1
    item = items[0]
    assert item.course_code == "CSEN 501"
    assert "Quiz 1" in item.text and "/ 10" in item.text
    assert "Lab Test 1" in item.text


def test_parse_attendance():
    items = parse_attendance(page("portal_attendance.html"))
    assert len(items) == 2
    assert {i.course_code for i in items} == {"CSEN 502", "CSEN 605"}
    assert all("Absence level" in i.text for i in items)


def test_parse_exam_seats():
    items = parse_exam_seats(page("portal_exam_seats.html"))
    assert len(items) == 7
    toc = next(i for i in items if i.course_code == "CSEN 502")
    assert "Exam hall 3" in toc.text and "20 - October - 2026" in toc.text


def test_parse_registered_courses():
    items = parse_registered_courses(page("portal_registered.html"))
    assert len(items) == 7
    assert any(i.course_code == "CSEN 503" for i in items)


def test_aspnet_form_fields_has_viewstate():
    fields = aspnet_form_fields(page("portal_grades.html"))
    assert "__VIEWSTATE" in fields
    assert any(name.endswith("smCrsLst") for name in fields)


def test_parse_redirect_token():
    assert parse_redirect_token(page("portal_redirect.html")) == "11111111-2222-3333-4444-555555555555"
    assert parse_redirect_token(page("portal_grades.html")) is None


@pytest.mark.parametrize("html", ["", "<html></html>", "<<<not html"])
def test_parsers_never_raise_on_garbage(html):
    assert parse_cms_courses(html) == []
    assert parse_cms_course_page(html) == CmsCoursePage(title="", announcement_text="", files=[])
    for parser in (
        parse_notifications, parse_schedule, parse_grades_overview, parse_attendance,
        parse_exam_seats, parse_registered_courses,
    ):
        assert parser(html) == []
    assert parse_grade_course_options(html) == []
    assert parse_course_grades(html, "X") == []
    assert aspnet_form_fields(html) == {}
    assert parse_redirect_token(html) is None


def test_fixtures_carry_no_real_staff_contacts():
    import re

    for path in FIXTURES.glob("*.html"):
        html = path.read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z0-9._-]+@guc\.edu\.eg", html), path.name
    for item in parse_notifications(page("portal_notifications.html")):
        author = next(line for line in item.text.splitlines() if line.startswith("From: "))
        assert author.startswith("From: Staff Member"), author
