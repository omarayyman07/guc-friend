"""NTLM session and collectors for CMS and the portal, against a fixture-serving fake HTTP session."""

from io import BytesIO

import pytest

from app.guc_sources.client import (
    CMS_BASE,
    PORTAL_BASE,
    GucAuthError,
    GucSession,
    GucUnreachable,
    username_from_email,
)
from app.guc_sources.collector import collect_cms_course, collect_portal, fetch_cms_file, list_cms_courses
from app.guc_sources.parsers import CmsCourseRef, CmsFileRef
from tests.guc_fakes import NETWORK_ERROR, FakeHttp, cms_routes, portal_routes

PASSWORD = "Pw-Canary-93!"


def make_session(routes):
    http = FakeHttp(routes)
    return GucSession("test.student", PASSWORD, http=http), http


def test_username_from_email():
    assert username_from_email("Omar.X@student.guc.edu.eg") == "omar.x"
    assert username_from_email("  someone@guc.edu.eg ") == "someone"


def test_verify_portal_makes_exactly_one_request():
    session, http = make_session(portal_routes())
    session.verify_portal()
    assert http.requests == [("GET", PORTAL_BASE + "index.aspx")]


def test_verify_portal_401_raises_auth_error():
    session, http = make_session({("GET", PORTAL_BASE + "index.aspx"): (401, "denied")})
    with pytest.raises(GucAuthError):
        session.verify_portal()
    assert len(http.requests) == 1


def test_verify_portal_network_error_raises_unreachable():
    session, _ = make_session({("GET", PORTAL_BASE + "index.aspx"): NETWORK_ERROR})
    with pytest.raises(GucUnreachable):
        session.verify_portal()


def test_verify_portal_server_error_raises_unreachable():
    session, _ = make_session({("GET", PORTAL_BASE + "index.aspx"): (503, "down")})
    with pytest.raises(GucUnreachable):
        session.verify_portal()


def test_get_follows_portal_redirect_token():
    session, _ = make_session(portal_routes())
    html = session.get(PORTAL_BASE + "Scheduling/GroupSchedule.aspx")
    assert "scdTbl" in html


def test_collect_portal_returns_all_kinds():
    session, http = make_session(portal_routes())
    items = collect_portal(session)
    kinds = {item.kind for item in items}
    assert kinds == {"notification", "schedule", "grades", "attendance", "exam_seat", "registration"}
    grade_posts = [r for r in http.requests if r[0] == "POST"]
    assert len(grade_posts) == 7  # one postback per course in the grades dropdown


def test_collect_portal_skips_a_failing_page():
    routes = portal_routes()
    routes[("GET", PORTAL_BASE + "Attendance/ClassAttendance_ViewStudentAttendance_001.aspx")] = (500, "oops")
    session, _ = make_session(routes)
    kinds = {item.kind for item in collect_portal(session)}
    assert "attendance" not in kinds
    assert {"notification", "schedule", "grades"} <= kinds


def test_list_and_collect_cms_course():
    session, _ = make_session(cms_routes())
    courses = list_cms_courses(session)
    assert len(courses) == 7
    database = next(c for c in courses if c.course_id == 126)
    page = collect_cms_course(session, database)
    assert page.title == "Data Base I"
    assert len(page.files) == 69


def _docx_bytes(text: str) -> bytes:
    import docx

    document = docx.Document()
    document.add_paragraph(text)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


COURSE = CmsCourseRef(course_id=126, season_id=70, code="CSEN 501", name="Data Base I")


def test_fetch_cms_file_skips_large_and_unknown():
    big = CmsFileRef(path="/Uploads/70/126/1/big.pdf", title="Big", type_label="Lecture slides", week="2026-11-21")
    archive = CmsFileRef(path="/Uploads/70/126/1/tests.zip", title="Tests", type_label="Lab manual", week="2026-11-21")
    session, http = make_session({("GET", CMS_BASE.rstrip("/") + big.path): (200, b"%PDF" + b"0" * (16 * 1024 * 1024))})
    assert fetch_cms_file(session, big) == ""
    assert fetch_cms_file(session, archive) == ""
    assert ("GET", CMS_BASE.rstrip("/") + archive.path) not in http.requests


def test_fetch_cms_file_redacts():
    ref = CmsFileRef(path="/Uploads/70/126/1/accounts.docx", title="Accounts", type_label="Lab manual", week="2026-9-5")
    session, _ = make_session({("GET", CMS_BASE.rstrip("/") + ref.path): (200, _docx_bytes("Mail: lab@x.com\nPassword: SECRET123"))})
    text = fetch_cms_file(session, ref)
    assert "lab@x.com" in text
    assert "SECRET123" not in text


def test_closed_session_refuses_requests():
    session, http = make_session(portal_routes())
    session.close()
    assert http.closed is True
    assert http.auth is None
    with pytest.raises(GucUnreachable):
        session.get(PORTAL_BASE + "index.aspx")


def test_close_drops_the_password():
    session, _ = make_session(portal_routes())
    session.close()
    assert PASSWORD not in repr(vars(session))


def test_errors_never_contain_password():
    for route in [(401, "denied"), (503, "down"), NETWORK_ERROR]:
        session, _ = make_session({("GET", PORTAL_BASE + "index.aspx"): route})
        with pytest.raises((GucAuthError, GucUnreachable)) as caught:
            session.verify_portal()
        assert PASSWORD not in str(caught.value)
        assert PASSWORD not in repr(caught.value)


def test_fetch_cms_file_failed_download_returns_none():
    ref = CmsFileRef(path="/Uploads/70/126/1/l1.pdf", title="L1", type_label="Lecture slides", week="2026-9-5")
    session, _ = make_session({("GET", CMS_BASE.rstrip("/") + ref.path): (500, "oops")})
    assert fetch_cms_file(session, ref) is None


def test_verify_portal_uses_a_short_timeout():
    seen = {}

    class Recording(FakeHttp):
        def request(self, method, url, timeout=None, **kwargs):
            seen["timeout"] = timeout
            return super().request(method, url, timeout=timeout, **kwargs)

    session = GucSession("test.student", PASSWORD, http=Recording(portal_routes()))
    session.verify_portal()
    assert seen["timeout"] <= 10


def test_auth_error_carries_no_context():
    session, _ = make_session({("GET", PORTAL_BASE + "index.aspx"): (401, "denied")})
    with pytest.raises(GucAuthError) as caught:
        session.verify_portal()
    assert caught.value.__context__ is None and caught.value.__cause__ is None
