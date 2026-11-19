"""
In-memory "Connect GUC" jobs: one background thread per user collects the
portal (first: small and most time-sensitive), then CMS.

The GucSession -- the only holder of the password -- is closed in a
finally block on every path: success, failure, deadline. Jobs live in
memory only (single uvicorn worker), so a restart drops them, and the
password with them. A stopped or killed job resumes on the next connect:
CMS files already stored are skipped by download path.

Public job dicts carry status/progress and a fixed error code only --
never a credential or page content.
"""

import threading
import time
from dataclasses import replace
from datetime import datetime, timezone

from ..observability.logging import get_logger
from .client import GucAuthError, GucSession
from .collector import collect_cms_course, collect_portal, fetch_cms_file, list_cms_courses

logger = get_logger("guc_sources")


class ConnectBusy(Exception):
    pass


class _Deadline(Exception):
    pass


class ConnectJobs:

    def __init__(self, service, max_seconds: int = 1200, clock=time.monotonic):
        self.service = service
        self.max_seconds = max_seconds
        self._clock = clock
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def latest_for_user(self, user_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(user_id)
            return dict(job) if job else None

    def start(self, user_id: str, session: GucSession) -> dict:
        with self._lock:
            current = self._jobs.get(user_id)
            if current and current["status"] == "running":
                raise ConnectBusy()
            job = {
                "status": "running", "stage": "portal", "courses_done": 0, "courses_total": 0,
                "files_done": 0, "portal_items": 0, "error": None,
                "started_at": datetime.now(timezone.utc).isoformat(), "finished_at": None,
            }
            self._jobs[user_id] = job
        thread = threading.Thread(target=self._run, args=(user_id, job, session), daemon=True)
        thread.start()
        return self.latest_for_user(user_id)

    def _update(self, job: dict, **fields) -> None:
        with self._lock:
            job.update(fields)

    def _run(self, user_id: str, job: dict, session: GucSession) -> None:
        started = self._clock()

        def check_deadline():
            if self._clock() - started >= self.max_seconds:
                raise _Deadline()

        listed_paths: list[str] = []
        announcements = []
        try:
            check_deadline()
            items = collect_portal(session)
            self.service.save_portal(user_id, items)
            self._update(job, portal_items=len(items), stage="cms")

            check_deadline()
            courses = list_cms_courses(session)
            self._update(job, courses_total=len(courses))
            known = self.service.database.known_file_paths()

            for course in courses:
                check_deadline()
                try:
                    page = collect_cms_course(session, course)
                except GucAuthError:
                    raise
                except Exception:
                    logger.warning("guc_cms_course_failed", extra={"course": course.code})
                    self._update(job, courses_done=job["courses_done"] + 1)
                    continue
                course = replace(course, name=page.title or course.name)
                if page.announcement_text:
                    announcements.append((course, page.announcement_text))
                for file in page.files:
                    listed_paths.append(file.path)
                    if file.path in known:
                        continue
                    check_deadline()
                    text = fetch_cms_file(session, file)
                    if text is None:
                        continue  # download failed: not stored, so the next connect retries it
                    self.service.save_cms_file(course, file, text)
                    known.add(file.path)
                    self._update(job, files_done=job["files_done"] + 1)
                self._update(job, courses_done=job["courses_done"] + 1)

            self._save_cms(user_id, announcements, listed_paths, keep_previous=False)
            self.service.mark_connected(user_id, "done")
            self._update(job, status="done", stage="finished")
        except _Deadline:
            self._save_cms(user_id, announcements, listed_paths, keep_previous=True)
            self.service.mark_connected(user_id, "partial")
            self._update(job, status="stopped", error="timed_out")
        except GucAuthError:
            self._update(job, status="failed", error="signed_out")
        except Exception as error:
            logger.error("guc_connect_failed", extra={"error_class": type(error).__name__})
            self._update(job, status="failed", error="internal")
        finally:
            session.close()
            self._update(job, finished_at=datetime.now(timezone.utc).isoformat())
            logger.info("guc_connect_finished", extra={"status": job["status"], "files": job["files_done"]})

    def _save_cms(self, user_id, announcements, listed_paths, keep_previous: bool) -> None:
        if announcements:
            self.service.save_cms_announcements(user_id, announcements)
        if keep_previous:
            listed_paths = sorted(set(listed_paths) | set(self.service.database.linked_paths(user_id)))
        if listed_paths:
            self.service.link_files(user_id, listed_paths)
