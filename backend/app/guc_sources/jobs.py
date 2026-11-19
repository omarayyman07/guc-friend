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


class _Cancelled(Exception):
    pass


class ConnectJobs:

    def __init__(self, service, max_seconds: int = 1200, clock=time.monotonic):
        self.service = service
        self.max_seconds = max_seconds
        self._clock = clock
        self._jobs: dict[str, dict] = {}
        self._control: dict[str, dict] = {}  # per-user {"session", "cancel"} -- never exposed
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
            control = {"session": session, "cancel": threading.Event()}
            self._control[user_id] = control
        try:
            threading.Thread(target=self._run, args=(user_id, job, session, control["cancel"]), daemon=True).start()
        except Exception:
            session.close()
            self._update(job, status="failed", error="internal", finished_at=datetime.now(timezone.utc).isoformat())
            raise
        return self.latest_for_user(user_id)

    def cancel(self, user_id: str) -> bool:
        """Stop this user's running connect (used by "delete all my GUC data"); closes its session at once."""
        with self._lock:
            control = self._control.get(user_id)
            job = self._jobs.get(user_id)
            if not control or not job or job["status"] != "running":
                return False
            control["cancel"].set()
        control["session"].close()
        return True

    def _update(self, job: dict, **fields) -> None:
        with self._lock:
            job.update(fields)

    def _run(self, user_id: str, job: dict, session: GucSession, cancel: threading.Event) -> None:
        started = self._clock()

        def check():
            if cancel.is_set():
                raise _Cancelled()
            if self._clock() - started >= self.max_seconds:
                raise _Deadline()

        listed_paths: list[str] = []
        announcements = []
        try:
            check()
            items = collect_portal(session)
            check()
            self.service.save_portal(user_id, items)
            # Recorded now, not only at the end: a connect cut short (panel
            # closed, server asleep) must still date the data it saved, so
            # the "may be out of date" note works.
            self.service.mark_connected(user_id, "partial")
            self._update(job, portal_items=len(items), stage="cms")

            check()
            courses = list_cms_courses(session)
            self._update(job, courses_total=len(courses))
            known = self.service.database.known_file_paths()

            for course in courses:
                check()
                try:
                    page = collect_cms_course(session, course)
                except GucAuthError:
                    raise
                except Exception:
                    if cancel.is_set():
                        raise _Cancelled() from None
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
                    check()
                    text = fetch_cms_file(session, file)
                    if text is None:
                        continue  # download failed: not stored, so the next connect retries it
                    check()
                    self.service.save_cms_file(course, file, text)
                    known.add(file.path)
                    self._update(job, files_done=job["files_done"] + 1)
                self._update(job, courses_done=job["courses_done"] + 1)

            check()
            self._save_cms(user_id, announcements, listed_paths, keep_previous=False)
            self.service.mark_connected(user_id, "done")
            self._update(job, status="done", stage="finished")
        except _Cancelled:
            self._update(job, status="cancelled", error="cancelled")
        except _Deadline:
            self._update(job, status="stopped", error="timed_out")
            self._quietly(self._save_cms, user_id, announcements, listed_paths, keep_previous=True)
        except GucAuthError:
            self._update(job, status="failed", error="cancelled" if cancel.is_set() else "signed_out")
        except Exception as error:
            if cancel.is_set():
                self._update(job, status="cancelled", error="cancelled")
            else:
                logger.error("guc_connect_failed", extra={"error_class": type(error).__name__})
                self._update(job, status="failed", error="internal")
        finally:
            session.close()
            if cancel.is_set():
                # A save may have raced the delete: remove anything written after it.
                self._quietly(self.service.delete_all, user_id)
                self._update(job, status="cancelled", error="cancelled")
            if job["status"] == "running":
                self._update(job, status="failed", error="internal")
            self._update(job, finished_at=datetime.now(timezone.utc).isoformat())
            with self._lock:
                if self._control.get(user_id, {}).get("session") is session:
                    self._control.pop(user_id, None)
            logger.info("guc_connect_finished", extra={"status": job["status"], "files": job["files_done"]})

    @staticmethod
    def _quietly(func, *args, **kwargs) -> None:
        try:
            func(*args, **kwargs)
        except Exception as error:
            logger.error("guc_connect_cleanup_failed", extra={"error_class": type(error).__name__})

    def _save_cms(self, user_id, announcements, listed_paths, keep_previous: bool) -> None:
        if announcements:
            self.service.save_cms_announcements(user_id, announcements)
        if keep_previous:
            listed_paths = sorted(set(listed_paths) | set(self.service.database.linked_paths(user_id)))
        if listed_paths:
            self.service.link_files(user_id, listed_paths)
