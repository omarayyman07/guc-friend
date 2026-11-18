"""
Import relay: lets students import their GUC Inbox from the GUC Friend
website even though GUC's mail server doesn't answer GUC Friend's host.

This program runs on a computer inside Egypt (one GUC mail does answer).
It asks GUC Friend for work over HTTPS (long-poll; no inbound port). For
each job -- a student who typed their GUC email + password on the site --
it signs in to mail.guc.edu.eg ONCE, reads the last N months of that
student's Inbox (read-only), uploads the text to GUC Friend for that
student only, then drops the password.

The student's password is only ever held in memory for the length of one
job. It is never written to disk, Credential Manager or logs, and a
rejected sign-in is never retried (no lockouts). Logs carry counts and
statuses only.
"""

import logging
import time
from datetime import datetime, timedelta, timezone

import httpx

from .mailbox import EwsMailbox, MailboxAuthError, MailboxError
from .sync import BATCH_SIZE, build_payload

MAX_IMPORT_ITEMS = 3000
CLAIM_WAIT_SECONDS = 20

logger = logging.getLogger("guc_mail_agent.relay")


class RelayAuthError(RuntimeError):
    """GUC Friend rejected the relay token."""


class RelayError(RuntimeError):
    """Network or server problem talking to GUC Friend."""


class JobGone(RuntimeError):
    """GUC Friend no longer has this job running (cancelled, timed out, or the student deleted their data)."""


class PayloadRejected(RuntimeError):
    pass


class RelayClient:

    def __init__(self, base_url: str, token: str, client: httpx.Client | None = None):
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._client = client or httpx.Client(timeout=CLAIM_WAIT_SECONDS + 30)

    def _post(self, path: str, body: dict) -> httpx.Response:
        try:
            response = self._client.post(f"{self._base_url}{path}", json=body, headers=self._headers)
        except httpx.HTTPError as error:
            raise RelayError(type(error).__name__) from None
        if response.status_code == 401:
            raise RelayAuthError()
        return response

    def claim(self, wait_seconds: float = CLAIM_WAIT_SECONDS) -> dict | None:
        response = self._post("/mail/relay/claim", {"wait_seconds": wait_seconds})
        if response.status_code >= 400:
            raise RelayError(str(response.status_code))
        return response.json().get("job")

    def upload(self, job_id: str, emails: list[dict]) -> dict:
        response = self._post(f"/mail/relay/jobs/{job_id}/emails", {"emails": emails})
        if response.status_code in (403, 404):
            raise JobGone()
        if response.status_code in (413, 422):
            raise PayloadRejected(str(response.status_code))
        if response.status_code >= 400:
            raise RelayError(str(response.status_code))
        return response.json()

    def finish(self, job_id: str, ok: bool, error: str | None = None) -> None:
        response = self._post(f"/mail/relay/jobs/{job_id}/finish", {"ok": ok, "error": error})
        if response.status_code >= 400 and response.status_code != 404:
            raise RelayError(str(response.status_code))


def _default_mailbox_factory(email: str, username: str, password: str, ews_server: str):
    return EwsMailbox(email, username, password, ews_server)


class RelayWorker:

    def __init__(self, client: RelayClient, mailbox_factory=None, ews_server: str = "mail.guc.edu.eg", now=None):
        self.client = client
        self.mailbox_factory = mailbox_factory or _default_mailbox_factory
        self.ews_server = ews_server
        self.now = now or (lambda: datetime.now(timezone.utc))

    def run_job(self, job: dict) -> str:
        """Runs one import job. Returns the outcome reported to GUC Friend."""

        job_id = job["id"]
        password = job.pop("password", None) or ""
        counts = {"fetched": 0, "accepted": 0, "duplicates": 0, "skipped": 0}

        try:
            try:
                mailbox = self.mailbox_factory(job["guc_email"], job["username"], password, self.ews_server)
            finally:
                password = None  # noqa: F841 -- drop our reference as soon as the mailbox is built

            end = self.now()
            start = end - timedelta(days=round(int(job["months"]) * 30.5))

            # Newest first, so the most recent mail is usable soonest.
            ids = [item_id for item_id, _ in reversed(mailbox.list_ids(start, end))][:MAX_IMPORT_ITEMS]

            for offset in range(0, len(ids), BATCH_SIZE):
                items = mailbox.fetch(ids[offset:offset + BATCH_SIZE])
                counts["fetched"] += len(items)
                if items:
                    self._upload(job_id, [build_payload(item) for item in items], counts)

            self.client.finish(job_id, ok=True)
            outcome = "done"

        except MailboxAuthError:
            self._finish_quietly(job_id, "wrong_password")
            outcome = "wrong_password"
        except MailboxError:
            self._finish_quietly(job_id, "mailbox_unreachable")
            outcome = "mailbox_unreachable"
        except JobGone:
            outcome = "cancelled"
        except (RelayError, RelayAuthError):
            self._finish_quietly(job_id, "upload_failed")
            outcome = "upload_failed"
        except Exception as error:  # never let one job kill the relay
            logger.error("job_crashed error_class=%s", type(error).__name__)
            self._finish_quietly(job_id, "internal")
            outcome = "internal"

        logger.info(
            "import_finished outcome=%s fetched=%d imported=%d duplicates=%d skipped=%d",
            outcome, counts["fetched"], counts["accepted"], counts["duplicates"], counts["skipped"],
        )
        return outcome

    def _upload(self, job_id: str, payloads: list[dict], counts: dict) -> None:
        try:
            result = self.client.upload(job_id, payloads)
            counts["accepted"] += result.get("accepted", 0)
            counts["duplicates"] += result.get("duplicates", 0)
        except PayloadRejected:
            # One bad email must not sink the import: send them one at a time.
            for payload in payloads:
                try:
                    result = self.client.upload(job_id, [payload])
                    counts["accepted"] += result.get("accepted", 0)
                    counts["duplicates"] += result.get("duplicates", 0)
                except PayloadRejected:
                    counts["skipped"] += 1

    def _finish_quietly(self, job_id: str, error: str) -> None:
        try:
            self.client.finish(job_id, ok=False, error=error)
        except Exception:
            pass

    def serve_once(self) -> str | None:
        """One long-poll. Returns the job outcome, or None if no job arrived."""

        job = self.client.claim()
        if job is None:
            return None
        return self.run_job(job)

    def serve_forever(self, sleep=time.sleep) -> None:
        logger.info("relay_started")
        while True:
            try:
                self.serve_once()
            except RelayAuthError:
                logger.error("relay_token_rejected -- run relay-setup again and update GUC Friend")
                sleep(60)
            except RelayError as error:
                logger.warning("guc_friend_unreachable error=%s -- retrying", error)
                sleep(10)
