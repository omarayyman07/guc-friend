"""
The deterministic sync cycle. No AI: every email in the window is sent,
in order, exactly once.

One cycle:
1. Refuse to touch the mailbox if a previous sign-in was rejected
   (lockout guard) or the ingest token was revoked.
2. Work out the time ranges to scan:
   - first run: [now - history_days, now)
   - history extended: a one-time backfill [new start, old start)
   - always: [high-water mark - 10 min, now)  (the overlap catches mail
     delivered late or stamped by a skewed clock)
3. List ids (cheap), drop ones already uploaded, fetch the rest in
   batches of 20, extract attachment text, upload.
4. Mark items processed and advance the high-water mark only after the
   server confirmed the batch.

Logs carry counts and statuses only -- never subjects, bodies, addresses
or secrets.
"""

import logging
from datetime import datetime, timedelta, timezone

from .attachments import extract_attachment_text
from .config import AgentConfig
from .mailbox import MailboxAuthError, MailboxError, MailboxItem
from .state import StateStore
from .uploader import NotAllowed, TokenRevoked, UploadError, UploadRejected

BATCH_SIZE = 20
MAX_ITEMS_PER_RUN = 200
OVERLAP = timedelta(minutes=10)
MAX_BODY_CHARS = 50_000
MAX_ATTACHMENTS = 10

logger = logging.getLogger("guc_mail_agent.sync")


def build_payload(item: MailboxItem) -> dict:

    attachments = []

    for filename, data in item.attachments:
        if len(attachments) >= MAX_ATTACHMENTS:
            break
        text = extract_attachment_text(filename, data)
        if text:
            attachments.append({"filename": filename[:255], "text": text})

    received_at = item.received_at
    if received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=timezone.utc)

    return {
        "external_id": item.external_id,
        "subject": (item.subject or "")[:1000],
        "sender_name": (item.sender_name or "")[:255],
        "sender_email": (item.sender_email or "")[:320],
        "received_at": received_at.isoformat(),
        "body_text": (item.body_text or "")[:MAX_BODY_CHARS],
        "attachments": attachments,
    }


class _Stop(Exception):
    def __init__(self, status: str):
        self.status = status


class SyncEngine:

    def __init__(self, config: AgentConfig, state: StateStore, mailbox_factory, uploader, now=None):
        self.config = config
        self.state = state
        self.mailbox_factory = mailbox_factory
        self.uploader = uploader
        self.now = now or (lambda: datetime.now(timezone.utc))

    def run_once(self) -> dict:

        counts = {"fetched": 0, "uploaded": 0, "duplicates": 0, "skipped": 0}

        if self.state.needs_reconnect():
            logger.warning("sync_blocked reason=needs_reconnect (run setup again)")
            return {**counts, "status": "needs_reconnect"}

        if self.state.token_revoked():
            logger.warning("sync_blocked reason=token_revoked (run setup again with a new token)")
            return {**counts, "status": "token_revoked"}

        now = self.now()
        desired_start = now - timedelta(days=int(self.config.history_days))
        window_start = self.state.window_start()
        high_water = self.state.high_water_mark()

        # (start, end, advances_high_water)
        ranges = []
        if window_start is None:
            ranges.append((desired_start, now, True))
        else:
            if desired_start < window_start:
                ranges.append((desired_start, window_start, False))
            ranges.append(((high_water - OVERLAP) if high_water else window_start, now, True))

        status = "ok"

        try:
            mailbox = self.mailbox_factory()

            for start, end, advances in ranges:
                if not self._sync_range(mailbox, start, end, advances, counts):
                    status = "partial"
                    break

        except MailboxAuthError:
            self.state.set_needs_reconnect(True)
            logger.error("mailbox_auth_failed -- stopped; no further sign-in attempts until setup is re-run")
            return {**counts, "status": "needs_reconnect"}
        except MailboxError as error:
            logger.warning("mailbox_unavailable error_class=%s -- will retry next cycle", error)
            return {**counts, "status": "mailbox_error"}
        except _Stop as stop:
            return {**counts, "status": stop.status}

        if status == "ok":
            if window_start is None or desired_start < window_start:
                self.state.set_window_start(desired_start)
            self.state.set_last_sync(now.isoformat())

        logger.info(
            "sync_completed status=%s fetched=%d uploaded=%d duplicates=%d skipped=%d",
            status, counts["fetched"], counts["uploaded"], counts["duplicates"], counts["skipped"],
        )

        return {**counts, "status": status}

    def _sync_range(self, mailbox, start, end, advances: bool, counts: dict) -> bool:
        """Returns False if the per-run cap stopped it early (resumes next cycle)."""

        pending = [(item_id, received) for item_id, received in mailbox.list_ids(start, end)
                   if not self.state.is_processed(item_id)]

        for offset in range(0, len(pending), BATCH_SIZE):

            if counts["fetched"] >= MAX_ITEMS_PER_RUN:
                return False

            batch = pending[offset:offset + BATCH_SIZE]
            items = mailbox.fetch([item_id for item_id, _ in batch])
            counts["fetched"] += len(items)

            self._upload(items, counts)

            if advances and items:
                newest = max(item.received_at for item in items)
                current = self.state.high_water_mark()
                if current is None or newest > current:
                    self.state.set_high_water_mark(newest)

        return True

    def _upload(self, items: list[MailboxItem], counts: dict) -> None:

        payloads = [build_payload(item) for item in items]

        try:
            result = self.uploader.upload(payloads)
        except UploadRejected:
            # One bad email must not block the whole inbox: send them one by one.
            result = {"accepted": 0, "duplicates": 0}
            for payload in payloads:
                try:
                    single = self.uploader.upload([payload])
                    result["accepted"] += single.get("accepted", 0)
                    result["duplicates"] += single.get("duplicates", 0)
                except UploadRejected:
                    counts["skipped"] += 1
                    logger.warning("email_skipped reason=rejected_by_server")
                except UploadError as error:
                    self._raise_stop(error)
        except UploadError as error:
            self._raise_stop(error)

        self.state.mark_processed([item.external_id for item in items])
        counts["uploaded"] += result.get("accepted", 0)
        counts["duplicates"] += result.get("duplicates", 0)

    def _raise_stop(self, error: UploadError):

        if isinstance(error, TokenRevoked):
            self.state.set_token_revoked(True)
            logger.error("upload_stopped reason=token_revoked -- create a new token in GUC Friend and run setup")
            raise _Stop("token_revoked")

        if isinstance(error, NotAllowed):
            logger.error("upload_stopped reason=not_allowed (inbox sync not enabled for this account)")
            raise _Stop("not_allowed")

        logger.warning("upload_failed error=%s -- will retry next cycle", error)
        raise _Stop("upload_error")
