"""A fake requests.Session that serves the anonymised GUC fixtures and records every request (no network)."""

from pathlib import Path

import requests

from app.guc_sources.client import CMS_BASE, PORTAL_BASE

FIXTURES = Path(__file__).parent / "fixtures" / "guc"
REDIRECT_TOKEN = "11111111-2222-3333-4444-555555555555"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeResponse:
    def __init__(self, status: int, body: bytes):
        self.status_code = status
        self.content = body
        self.text = body.decode("utf-8", errors="replace")

    def iter_content(self, chunk_size=65536):
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start:start + chunk_size]

    def close(self):
        pass


class FakeHttp:
    """routes: {(method, url): (status, body) | callable(data) -> (status, body) | Exception}."""

    def __init__(self, routes=None, fallback=None):
        self.routes = dict(routes or {})
        self.fallback = fallback
        self.requests: list[tuple[str, str]] = []
        self.auth = None
        self.closed = False

    def request(self, method, url, data=None, timeout=None, stream=False, **_):
        self.requests.append((method, url))
        route = self.routes.get((method, url))
        if route is None and self.fallback is not None:
            route = self.fallback(method, url)
        if route is None:
            return FakeResponse(404, b"not found")
        if isinstance(route, Exception):
            raise route
        if callable(route):
            route = route(data)
        status, body = route
        return FakeResponse(status, body.encode("utf-8") if isinstance(body, str) else body)

    def close(self):
        self.closed = True


def portal_routes() -> dict:
    redirect = fixture("portal_redirect.html")
    routes = {
        ("GET", PORTAL_BASE + "index.aspx"): (200, fixture("portal_index.html")),
        ("GET", PORTAL_BASE + "Main/Notifications.aspx"): (200, fixture("portal_notifications.html")),
        ("GET", PORTAL_BASE + "Scheduling/GroupSchedule.aspx"): (200, redirect),
        ("GET", PORTAL_BASE + f"Scheduling/GroupSchedule.aspx?v={REDIRECT_TOKEN}"): (200, fixture("portal_schedule.html")),
        ("GET", PORTAL_BASE + "Grade/CheckGrade_01.aspx"): (200, fixture("portal_grades.html")),
        ("POST", PORTAL_BASE + "Grade/CheckGrade_01.aspx"): (200, fixture("portal_grades_course.html")),
        ("GET", PORTAL_BASE + "Attendance/ClassAttendance_ViewStudentAttendance_001.aspx"): (200, redirect),
        ("GET", PORTAL_BASE + f"Attendance/ClassAttendance_ViewStudentAttendance_001.aspx?v={REDIRECT_TOKEN}"): (
            200, fixture("portal_attendance.html")),
        ("GET", PORTAL_BASE + "Exam/ViewExamSeat_01.aspx"): (200, fixture("portal_exam_seats.html")),
        ("GET", PORTAL_BASE + "Registration/CourseRegistrationView_001.aspx"): (200, fixture("portal_registered.html")),
    }
    return routes


def cms_routes() -> dict:
    course_page = fixture("cms_course.html")
    return {
        ("GET", CMS_BASE + "apps/student/HomePageStn.aspx"): (200, course_page),
        ("GET", CMS_BASE + "apps/student/CourseViewStn.aspx?id=126&sid=70"): (200, course_page),
    }


NETWORK_ERROR = requests.ConnectionError("boom")


class FakeEmbedding:
    """Deterministic 384-d vectors from text hashes: fast, for flow tests that don't judge search quality."""

    @staticmethod
    def _vector(text):
        import hashlib

        import numpy as np

        seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)
        return np.random.default_rng(seed).standard_normal(384).astype("float32").tolist()

    def embed_documents(self, texts):
        return [self._vector(t) for t in texts]

    def embed_query(self, query):
        return self._vector(query)
