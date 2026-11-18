"""
Website import: a student types their GUC email + password into GUC
Friend, and a helper ("relay") running on a computer inside Egypt signs
in to mail.guc.edu.eg and imports the last few months of their Inbox.

Why a relay: GUC's mail server doesn't answer connections from GUC
Friend's hosting (US). It does answer from a computer in Egypt. So the
server never talks to GUC mail itself -- it hands the import job to the
relay, which polls for work over HTTPS (no inbound port needed).

Password handling -- the whole point of this module:
- Jobs live ONLY in this process's memory. Never in SQLite, never logged.
  (uvicorn runs a single worker, so one in-memory queue is the queue.)
- The password is handed to the relay exactly once, on claim, and wiped
  from memory in the same step. A job nobody claims within
  QUEUE_TIMEOUT is failed and wiped too. A restart drops every job.
- The relay authenticates with its own token; only the SHA-256 of that
  token is configured here (MAIL_RELAY_TOKEN_SHA256).
"""

import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass, field

QUEUE_TIMEOUT_SECONDS = 90          # a queued job must be claimed this fast, or it fails
RUNNING_TIMEOUT_SECONDS = 30 * 60   # an import can't run longer than this
RELAY_ONLINE_SECONDS = 60           # relay counts as online if it polled this recently
FINISHED_KEEP_SECONDS = 60 * 60     # finished job status stays visible for an hour
MAX_QUEUED_JOBS = 20

RELAY_TOKEN_PREFIX = "gfr_"

ERROR_MESSAGES = {
    "wrong_password": "GUC rejected that email or password. Nothing was imported. Check them and try again.",
    "mailbox_unreachable": "The helper couldn't reach GUC's mail server. Try again in a few minutes.",
    "helper_offline": "The import helper didn't pick up your request. Try again later.",
    "timed_out": "The import took too long and was stopped. Emails already imported are kept.",
    "upload_failed": "Some emails couldn't be saved. Try importing again.",
    "internal": "Something went wrong during the import. Try again.",
}


def hash_relay_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_relay_token() -> str:
    return RELAY_TOKEN_PREFIX + secrets.token_urlsafe(32)


@dataclass
class ImportJob:
    id: str
    user_id: str
    guc_email: str
    username: str
    months: int
    password: str | None = field(default=None, repr=False)
    status: str = "queued"            # queued | running | done | failed
    error: str | None = None
    accepted: int = 0
    duplicates: int = 0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def public(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "months": self.months,
            "guc_email": self.guc_email,
            "imported": self.accepted,
            "already_imported": self.duplicates,
            "error": self.error,
            "error_message": ERROR_MESSAGES.get(self.error) if self.error else None,
        }


class ImportBusy(Exception):
    """The user already has an import queued or running."""


class QueueFull(Exception):
    pass


class ImportRelay:

    def __init__(self, token_sha256: str = "", clock=time.time):
        self._token_sha256 = (token_sha256 or "").strip().lower()
        self._clock = clock
        self._jobs: dict[str, ImportJob] = {}
        self._queue: list[str] = []
        self._last_poll: float | None = None
        self._cond = threading.Condition()

    # ---- relay identity ----------------------------------------------

    @property
    def configured(self) -> bool:
        return bool(self._token_sha256)

    def verify_token(self, token: str) -> bool:
        if not self.configured or not token.startswith(RELAY_TOKEN_PREFIX):
            return False
        return hmac.compare_digest(hash_relay_token(token), self._token_sha256)

    def online(self) -> bool:
        with self._cond:
            return self._last_poll is not None and self._clock() - self._last_poll <= RELAY_ONLINE_SECONDS

    # ---- housekeeping --------------------------------------------------

    def _expire(self) -> None:
        """Caller holds the lock. Fails stale jobs (wiping any password) and forgets old finished ones."""

        now = self._clock()

        for job in list(self._jobs.values()):
            if job.status == "queued" and now - job.created_at > QUEUE_TIMEOUT_SECONDS:
                self._fail(job, "helper_offline")
            elif job.status == "running" and now - job.updated_at > RUNNING_TIMEOUT_SECONDS:
                self._fail(job, "timed_out")
            elif job.status in ("done", "failed") and now - job.updated_at > FINISHED_KEEP_SECONDS:
                del self._jobs[job.id]

        self._queue = [job_id for job_id in self._queue if self._jobs.get(job_id, None) and self._jobs[job_id].status == "queued"]

    def _fail(self, job: ImportJob, error: str) -> None:
        job.password = None
        job.status = "failed"
        job.error = error
        job.updated_at = self._clock()

    # ---- student side --------------------------------------------------

    def submit(self, user_id: str, guc_email: str, username: str, password: str, months: int) -> ImportJob:

        with self._cond:
            self._expire()

            for job in self._jobs.values():
                if job.user_id == user_id and job.status in ("queued", "running"):
                    raise ImportBusy()

            if len(self._queue) >= MAX_QUEUED_JOBS:
                raise QueueFull()

            job = ImportJob(
                id=secrets.token_urlsafe(12),
                user_id=user_id,
                guc_email=guc_email,
                username=username,
                months=months,
                password=password,
                created_at=self._clock(),
                updated_at=self._clock(),
            )
            self._jobs[job.id] = job
            self._queue.append(job.id)
            self._cond.notify_all()
            return job

    def latest_for_user(self, user_id: str) -> dict | None:
        with self._cond:
            self._expire()
            mine = [job for job in self._jobs.values() if job.user_id == user_id]
            if not mine:
                return None
            return max(mine, key=lambda job: job.created_at).public()

    def cancel_for_user(self, user_id: str) -> None:
        """Used by "Delete all my email data": stop any import that would refill the inbox."""
        with self._cond:
            for job in self._jobs.values():
                if job.user_id == user_id and job.status in ("queued", "running"):
                    self._fail(job, "internal")
            self._expire()

    # ---- relay side ----------------------------------------------------

    def claim(self, wait_seconds: float = 0) -> dict | None:
        """
        Next queued job with its credentials, or None after waiting up to
        wait_seconds. The password is removed from memory as it's handed over.
        """

        deadline = self._clock() + max(0.0, wait_seconds)

        with self._cond:
            while True:
                self._last_poll = self._clock()
                self._expire()

                if self._queue:
                    job = self._jobs[self._queue.pop(0)]
                    password, job.password = job.password, None
                    job.status = "running"
                    job.updated_at = self._clock()
                    return {
                        "id": job.id,
                        "guc_email": job.guc_email,
                        "username": job.username,
                        "password": password,
                        "months": job.months,
                    }

                remaining = deadline - self._clock()
                if remaining <= 0:
                    return None
                self._cond.wait(timeout=min(remaining, 5.0))

    def running_job(self, job_id: str) -> ImportJob | None:
        with self._cond:
            self._expire()
            job = self._jobs.get(job_id)
            return job if job is not None and job.status == "running" else None

    def record_upload(self, job_id: str, accepted: int, duplicates: int) -> None:
        with self._cond:
            job = self._jobs.get(job_id)
            if job is not None and job.status == "running":
                job.accepted += accepted
                job.duplicates += duplicates
                job.updated_at = self._clock()

    def finish(self, job_id: str, ok: bool, error: str | None = None) -> bool:
        with self._cond:
            job = self._jobs.get(job_id)
            if job is None or job.status != "running":
                return False
            if ok:
                job.status = "done"
                job.error = None
                job.updated_at = self._clock()
            else:
                self._fail(job, error if error in ERROR_MESSAGES else "internal")
            return True
