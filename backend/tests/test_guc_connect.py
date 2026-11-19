"""Connect GUC: portal-first single sign-in attempt, background collection, resume, password hygiene. No network."""

import logging
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.guc_sources.client import CMS_BASE, PORTAL_BASE, GucSession
from app.guc_sources.database import GucSourcesDatabase
from app.guc_sources.jobs import ConnectBusy, ConnectJobs
from app.guc_sources.service import GucSourcesService
from app.guc_sources.site_index import SiteIndex
from app.main import Source, app
from app.mail.relay import ImportBusy
from tests.conftest import TEST_USER, TEST_USER_ID
from tests.guc_fakes import FakeEmbedding, FakeHttp, cms_routes, fixture, portal_routes

client = TestClient(app)
PASSWORD = "Pw-Canary-93!"
COURSE_IDS = [124, 411, 125, 429, 126, 127, 34]


def course_page_for(course_id: int) -> str:
    return fixture("cms_course.html").replace("/Uploads/70/126/", f"/Uploads/70/{course_id}/")


def expected_paths() -> set[str]:
    from app.guc_sources.parsers import parse_cms_course_page

    return {f.path for course_id in COURSE_IDS for f in parse_cms_course_page(course_page_for(course_id)).files}


def all_routes(hooks=None):
    routes = {**portal_routes(), **cms_routes()}
    for course_id in COURSE_IDS:
        url = CMS_BASE + f"apps/student/CourseViewStn.aspx?id={course_id}&sid=70"
        body = course_page_for(course_id)
        hook = (hooks or {}).get(course_id)
        routes[("GET", url)] = (lambda data, b=body, h=hook: (h and h(), (200, b))[1])
    return routes


class FakeRelay:
    def __init__(self, configured=True, online=True, busy=False):
        self.configured, self._online, self.busy = configured, online, busy
        self.submitted = []

    def online(self):
        return self._online

    def submit(self, user_id, guc_email, username, password, months):
        if self.busy:
            raise ImportBusy()
        self.submitted.append((user_id, guc_email, months))
        return type("Job", (), {"public": lambda self: {"status": "queued"}})()

    def latest_for_user(self, user_id):
        return None

    def cancel_for_user(self, user_id):
        pass


class Env:
    def __init__(self, monkeypatch, tmp_path, routes=None, relay=None, max_seconds=1200, clock=time.monotonic,
                 downloads_ok=True):
        self.downloads_ok = downloads_ok
        self.db_path = tmp_path / "guc.db"
        self.service = GucSourcesService(FakeEmbedding(), database=GucSourcesDatabase(db_path=self.db_path),
                                         site_index=SiteIndex(tmp_path / "no_site.db"))
        self.jobs = ConnectJobs(self.service, max_seconds=max_seconds, clock=clock)
        self.relay = relay or FakeRelay()
        self.sessions: list[GucSession] = []
        self.https: list[FakeHttp] = []
        self.routes = routes if routes is not None else all_routes()
        monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", {TEST_USER.email.lower()})
        monkeypatch.setattr(main_module, "guc_service", self.service)
        monkeypatch.setattr(main_module, "connect_jobs", self.jobs)
        monkeypatch.setattr(main_module, "import_relay", self.relay)
        monkeypatch.setattr(main_module, "GucSession", self.make_session)

    def make_session(self, username, password):
        ok = self.downloads_ok
        http = FakeHttp(self.routes, fallback=lambda m, u: (200, b"") if ok and "/Uploads/" in u else None)
        session = GucSession(username, password, http=http)
        self.https.append(http)
        self.sessions.append(session)
        return session

    def connect(self, months=3):
        return client.post("/guc/connect", json={"guc_email": "test.student@student.guc.edu.eg",
                                                 "password": PASSWORD, "months": months})

    def wait_done(self, timeout=60):
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = client.get("/guc/status").json()["job"]
            if job and job["status"] != "running":
                return job
            time.sleep(0.05)
        raise AssertionError("connect job did not finish")


@pytest.fixture
def env(monkeypatch, tmp_path):
    return Env(monkeypatch, tmp_path)


def test_wrong_password_stops_before_cms_and_relay(monkeypatch, tmp_path):
    env = Env(monkeypatch, tmp_path, routes={("GET", PORTAL_BASE + "index.aspx"): (401, "denied")})
    response = env.connect()
    assert response.status_code == 400
    assert "name before @" in response.json()["error"]["message"]
    assert env.https[0].requests == [("GET", PORTAL_BASE + "index.aspx")]
    assert env.relay.submitted == []
    assert env.jobs.latest_for_user(TEST_USER_ID) is None
    assert env.sessions[0].closed


def test_portal_unreachable_is_503(monkeypatch, tmp_path):
    env = Env(monkeypatch, tmp_path, routes={("GET", PORTAL_BASE + "index.aspx"): (503, "down")})
    assert env.connect().status_code == 503
    assert env.relay.submitted == []


def test_connect_happy_path_collects_and_queues_email(env):
    response = env.connect(months=3)
    assert response.status_code == 202
    body = response.json()
    assert body["email"]["status"] == "queued"
    assert env.relay.submitted == [(TEST_USER_ID, "test.student@student.guc.edu.eg", 3)]
    job = env.wait_done()
    assert job["status"] == "done" and job["courses_done"] == job["courses_total"] == 7
    status = client.get("/guc/status").json()
    assert status["available"] is True
    assert status["portal_items"] > 100 and status["cms_files"] == len(expected_paths())
    assert status["last_status"] == "done"


def test_relay_offline_still_connects_guc(monkeypatch, tmp_path):
    env = Env(monkeypatch, tmp_path, relay=FakeRelay(online=False))
    body = env.connect().json()
    assert body["email"]["status"] == "unavailable"
    assert env.wait_done()["status"] == "done"


def test_relay_busy_reports_busy(monkeypatch, tmp_path):
    env = Env(monkeypatch, tmp_path, relay=FakeRelay(busy=True))
    assert env.connect().json()["email"]["status"] == "busy"
    env.wait_done()


def test_second_connect_while_running_is_409_and_closes_session(monkeypatch, tmp_path):
    release = {"go": False}

    def hold():
        while not release["go"]:
            time.sleep(0.01)

    env = Env(monkeypatch, tmp_path, routes=all_routes(hooks={124: hold}))
    assert env.connect().status_code == 202
    second = env.connect()
    assert second.status_code == 409
    assert env.sessions[1].closed
    release["go"] = True
    env.wait_done()


def test_job_deadline_stops_and_closes_session(monkeypatch, tmp_path):
    env = Env(monkeypatch, tmp_path, max_seconds=0)
    env.connect()
    job = env.wait_done()
    assert job["status"] == "stopped" and job["error"] == "timed_out"
    assert env.sessions[0].closed


def test_session_closed_after_success_and_failure(monkeypatch, tmp_path):
    env = Env(monkeypatch, tmp_path)
    env.connect()
    env.wait_done()
    assert env.sessions[0].closed

    routes = all_routes()
    routes[("GET", CMS_BASE + "apps/student/HomePageStn.aspx")] = (401, "signed out")
    second = tmp_path / "second"
    second.mkdir()
    env2 = Env(monkeypatch, second, routes=routes)
    env2.connect()
    job = env2.wait_done()
    assert job["status"] == "failed"
    assert env2.sessions[0].closed


def test_failed_download_is_retried_on_next_connect(monkeypatch, tmp_path):
    env = Env(monkeypatch, tmp_path, downloads_ok=False)
    env.connect()
    env.wait_done()
    # every download 404s in the fake: readable files must stay un-stored so the next connect retries them;
    # unreadable types (.zip, .rar) are a permanent skip and may be recorded
    known = env.service.database.known_file_paths()
    assert not [p for p in known if p.lower().endswith((".pdf", ".docx", ".pptx"))]


def test_password_never_in_job_logs_or_db(env, caplog):
    caplog.set_level(logging.DEBUG)
    env.connect()
    job = env.wait_done()
    assert PASSWORD not in repr(job)
    assert PASSWORD not in repr(env.jobs.latest_for_user(TEST_USER_ID))
    assert PASSWORD not in caplog.text
    connection = sqlite3.connect(env.db_path)
    dump = "\n".join(connection.iterdump())
    connection.close()
    assert PASSWORD not in dump
    assert PASSWORD not in client.get("/guc/status").text


def test_reconnect_resumes_and_relinks(monkeypatch, tmp_path):
    clock = {"now": 0.0}

    def jump():
        clock["now"] = 10_000.0

    env = Env(monkeypatch, tmp_path, routes=all_routes(hooks={411: jump}), max_seconds=100, clock=lambda: clock["now"])
    env.connect()
    assert env.wait_done()["status"] == "stopped"
    first_downloads = {url for method, url in env.https[0].requests if "/Uploads/" in url}
    from app.guc_sources.parsers import parse_cms_course_page

    course_124 = {CMS_BASE.rstrip("/") + f.path for f in parse_cms_course_page(course_page_for(124)).files}
    assert first_downloads and first_downloads <= course_124

    clock["now"] = 0.0
    env.routes = all_routes()
    env.connect()
    assert env.wait_done()["status"] == "done"
    second_downloads = {url for method, url in env.https[1].requests if "/Uploads/" in url}
    assert not (second_downloads & first_downloads)
    assert client.get("/guc/status").json()["cms_files"] == len(expected_paths())


def test_not_allowed_user_gets_403_and_status_unavailable(env, monkeypatch):
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", set())
    assert env.connect().status_code == 403
    assert client.get("/guc/status").json() == {"available": False}


def test_delete_mail_also_deletes_guc_data(env):
    env.connect()
    env.wait_done()
    assert client.get("/guc/status").json()["portal_items"] > 0
    assert client.delete("/mail").status_code == 200
    status = client.get("/guc/status").json()
    assert status["portal_items"] == 0 and status["cms_files"] == 0


def test_delete_guc_endpoint(env):
    env.connect()
    env.wait_done()
    assert client.delete("/guc").status_code == 200
    assert client.get("/guc/status").json()["portal_items"] == 0


def test_ask_source_model_keeps_document_shape():
    assert Source(document="Doc.pdf", page=3).model_dump() == {"document": "Doc.pdf", "page": 3, "chunk_id": None,
                                                               "relevance": None}
    portal = Source(document="Quiz 7", type="portal", course="CSEN 502", received_at="2026-11-18").model_dump()
    assert portal["course"] == "CSEN 502" and "url" not in portal and "week" not in portal


def test_connect_jobs_unit_busy(tmp_path):
    service = GucSourcesService(FakeEmbedding(), database=GucSourcesDatabase(db_path=tmp_path / "g.db"),
                                site_index=SiteIndex(tmp_path / "none.db"))
    jobs = ConnectJobs(service)
    release = {"go": False}

    def hold():
        while not release["go"]:
            time.sleep(0.01)

    first = GucSession("u", PASSWORD, http=FakeHttp(all_routes(hooks={124: hold})))
    jobs.start("user-x", first)
    with pytest.raises(ConnectBusy):
        jobs.start("user-x", GucSession("u", PASSWORD, http=FakeHttp({})))
    release["go"] = True
    deadline = time.time() + 30
    while jobs.latest_for_user("user-x")["status"] == "running" and time.time() < deadline:
        time.sleep(0.05)
    assert jobs.latest_for_user("user-x")["status"] == "done"


# ---- final-review fixes ------------------------------------------------


def test_delete_during_connect_stops_it_and_nothing_comes_back(monkeypatch, tmp_path):
    release = {"go": False}

    def hold():
        while not release["go"]:
            time.sleep(0.01)

    env = Env(monkeypatch, tmp_path, routes=all_routes(hooks={411: hold}))
    env.connect()
    deadline = time.time() + 30
    while not env.service.database.get_user_chunks(TEST_USER_ID) and time.time() < deadline:
        time.sleep(0.05)  # portal saved, connect now held on the second course
    assert client.delete("/guc").status_code == 200
    release["go"] = True
    job = env.wait_done()
    assert job["status"] == "cancelled"
    assert env.sessions[0].closed
    assert env.service.database.get_user_chunks(TEST_USER_ID) == []
    assert env.service.database.linked_paths(TEST_USER_ID) == []
    assert env.service.database.get_connection(TEST_USER_ID) is None


def test_connect_cut_short_still_records_last_connect(monkeypatch, tmp_path):
    routes = all_routes()
    routes[("GET", CMS_BASE + "apps/student/HomePageStn.aspx")] = (401, "signed out")
    env = Env(monkeypatch, tmp_path, routes=routes)
    env.connect()
    assert env.wait_done()["status"] == "failed"
    connection = env.service.database.get_connection(TEST_USER_ID)
    assert connection is not None and connection["last_status"] == "partial"


def test_failing_save_in_error_path_never_leaves_job_running(monkeypatch, tmp_path):
    env = Env(monkeypatch, tmp_path, max_seconds=0)

    def boom(*args, **kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(env.service, "mark_connected", boom)
    env.connect()
    job = env.wait_done()
    assert job["status"] in ("failed", "stopped")
    assert env.sessions[0].closed


def test_wrong_password_response_keeps_no_exception_context(monkeypatch, tmp_path):
    from fastapi import HTTPException

    env = Env(monkeypatch, tmp_path, routes={("GET", PORTAL_BASE + "index.aspx"): (401, "denied")})
    captured = {}
    original = main_module.connect_guc

    def spy(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except HTTPException as error:
            captured["error"] = error
            raise

    monkeypatch.setattr(main_module, "connect_guc", spy)
    request = main_module.GucConnectRequest(guc_email="test.student@student.guc.edu.eg", password=PASSWORD)
    with pytest.raises(HTTPException):
        spy(request, current_user=main_module.UserPublic(**TEST_USER.model_dump()))
    assert captured["error"].__suppress_context__ is True
