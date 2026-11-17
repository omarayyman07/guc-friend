"""Sync engine against a fake mailbox and a fake uploader: import, incremental, dedupe, backfill, lockout guard, revoked token."""

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from guc_mail_agent import mailbox as mailbox_module
from guc_mail_agent.config import AgentConfig
from guc_mail_agent.mailbox import MailboxAuthError, MailboxItem
from guc_mail_agent.state import StateStore
from guc_mail_agent.sync import SyncEngine
from guc_mail_agent.uploader import TokenRevoked, UploadRejected

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)


def _item(n, days_ago=0.0, minutes_ago=0.0, subject=None, attachments=None):
    return MailboxItem(
        external_id=f"ews-{n}",
        subject=subject or f"Announcement {n}",
        sender_name="Dr. Hany",
        sender_email="hany@guc.edu.eg",
        received_at=NOW - timedelta(days=days_ago, minutes=minutes_ago),
        body_text=f"Body of email {n}",
        attachments=attachments or [],
    )


class FakeMailbox:
    def __init__(self, items, fail_auth=False):
        self.items = {item.external_id: item for item in items}
        self.fail_auth = fail_auth
        self.list_calls = []
        self.fetched = []

    def list_ids(self, start, end):
        if self.fail_auth:
            raise MailboxAuthError("rejected")
        self.list_calls.append((start, end))
        hits = [i for i in self.items.values() if start <= i.received_at < end]
        return [(i.external_id, i.received_at) for i in sorted(hits, key=lambda i: i.received_at)]

    def fetch(self, ids):
        self.fetched.extend(ids)
        return [self.items[i] for i in ids]


class FakeUploader:
    def __init__(self, revoke_after=None, reject_ids=()):
        self.batches = []
        self.revoke_after = revoke_after
        self.reject_ids = set(reject_ids)

    def upload(self, emails):
        if self.revoke_after is not None and len(self.batches) >= self.revoke_after:
            raise TokenRevoked()
        if any(e["external_id"] in self.reject_ids for e in emails):
            raise UploadRejected("422")
        self.batches.append(emails)
        return {"accepted": len(emails), "duplicates": 0}

    @property
    def uploaded_ids(self):
        return [e["external_id"] for batch in self.batches for e in batch]


@pytest.fixture
def state(tmp_path):
    return StateStore(tmp_path / "state.db")


def _config(history_days=180):
    return AgentConfig(
        server_url="https://example.ample.run", mailbox_email="s@student.guc.edu.eg",
        username="s@student.guc.edu.eg", history_days=history_days,
    )


def _engine(state, mailbox, uploader, config=None, now=NOW):
    return SyncEngine(config or _config(), state, lambda: mailbox, uploader, now=lambda: now)


def test_initial_import_respects_history_days(state):
    mailbox = FakeMailbox([_item(1, days_ago=200), _item(2, days_ago=100), _item(3, days_ago=1)])
    uploader = FakeUploader()
    result = _engine(state, mailbox, uploader).run_once()
    assert result["status"] == "ok"
    assert uploader.uploaded_ids == ["ews-2", "ews-3"]
    assert state.window_start() == NOW - timedelta(days=180)
    assert state.high_water_mark() == NOW - timedelta(days=1)


def test_upload_payload_shape(state):
    mailbox = FakeMailbox([_item(1, days_ago=1, attachments=[("notes.txt", b"ignored")])])
    uploader = FakeUploader()
    _engine(state, mailbox, uploader).run_once()
    email = uploader.batches[0][0]
    assert email == {
        "external_id": "ews-1",
        "subject": "Announcement 1",
        "sender_name": "Dr. Hany",
        "sender_email": "hany@guc.edu.eg",
        "received_at": (NOW - timedelta(days=1)).isoformat(),
        "body_text": "Body of email 1",
        "attachments": [],
    }


def test_batches_of_twenty(state):
    mailbox = FakeMailbox([_item(n, minutes_ago=n + 1) for n in range(45)])
    uploader = FakeUploader()
    _engine(state, mailbox, uploader).run_once()
    assert [len(b) for b in uploader.batches] == [20, 20, 5]


def test_already_processed_not_refetched(state):
    mailbox = FakeMailbox([_item(1, days_ago=1)])
    uploader = FakeUploader()
    _engine(state, mailbox, uploader).run_once()
    mailbox.fetched.clear()
    _engine(state, mailbox, uploader, now=NOW + timedelta(minutes=2)).run_once()
    assert mailbox.fetched == []
    assert uploader.uploaded_ids == ["ews-1"]


def test_incremental_overlap_catches_late_item(state):
    mailbox = FakeMailbox([_item(1, minutes_ago=30)])
    uploader = FakeUploader()
    _engine(state, mailbox, uploader).run_once()
    # An email stamped 5 minutes BEFORE the high-water mark shows up later
    # (server clock skew / delayed delivery): the 10-minute overlap catches it.
    mailbox.items["ews-late"] = MailboxItem(
        "ews-late", "Late", "TA", "ta@guc.edu.eg", NOW - timedelta(minutes=35), "late body", []
    )
    _engine(state, mailbox, uploader, now=NOW + timedelta(minutes=2)).run_once()
    assert "ews-late" in uploader.uploaded_ids


def test_incremental_run_only_lists_recent_window(state):
    mailbox = FakeMailbox([_item(1, days_ago=1)])
    uploader = FakeUploader()
    _engine(state, mailbox, uploader).run_once()
    mailbox.list_calls.clear()
    _engine(state, mailbox, uploader, now=NOW + timedelta(minutes=2)).run_once()
    assert mailbox.list_calls == [(NOW - timedelta(days=1) - timedelta(minutes=10), NOW + timedelta(minutes=2))]


def test_backfill_on_history_extension(state):
    mailbox = FakeMailbox([_item(1, days_ago=300), _item(2, days_ago=10)])
    uploader = FakeUploader()
    _engine(state, mailbox, uploader, config=_config(history_days=180)).run_once()
    assert uploader.uploaded_ids == ["ews-2"]
    _engine(state, mailbox, uploader, config=_config(history_days=365), now=NOW + timedelta(minutes=2)).run_once()
    assert uploader.uploaded_ids == ["ews-2", "ews-1"]
    assert state.window_start() == NOW + timedelta(minutes=2) - timedelta(days=365)


def test_auth_error_sets_needs_reconnect(state):
    mailbox = FakeMailbox([_item(1)], fail_auth=True)
    result = _engine(state, mailbox, FakeUploader()).run_once()
    assert result["status"] == "needs_reconnect"
    assert state.needs_reconnect() is True


def test_needs_reconnect_blocks_mailbox_calls(state):
    state.set_needs_reconnect(True)
    calls = []

    def factory():
        calls.append(1)
        return FakeMailbox([_item(1)])

    result = SyncEngine(_config(), state, factory, FakeUploader(), now=lambda: NOW).run_once()
    assert result["status"] == "needs_reconnect"
    assert calls == []  # no sign-in attempt at all -> cannot lock the GUC account


def test_401_stops_and_does_not_advance(state):
    mailbox = FakeMailbox([_item(n, minutes_ago=100 - n) for n in range(30)])
    uploader = FakeUploader(revoke_after=1)
    result = _engine(state, mailbox, uploader).run_once()
    assert result["status"] == "token_revoked"
    assert state.token_revoked() is True
    assert len(uploader.uploaded_ids) == 20
    assert not state.is_processed("ews-25")
    assert state.high_water_mark() == NOW - timedelta(minutes=100 - 19)
    # Next cycle does nothing until setup issues a new token.
    mailbox.list_calls.clear()
    assert _engine(state, mailbox, uploader).run_once()["status"] == "token_revoked"
    assert mailbox.list_calls == []


def test_rejected_email_is_isolated_and_skipped(state):
    mailbox = FakeMailbox([_item(1, minutes_ago=3), _item(2, minutes_ago=2), _item(3, minutes_ago=1)])
    uploader = FakeUploader(reject_ids={"ews-2"})
    result = _engine(state, mailbox, uploader).run_once()
    assert uploader.uploaded_ids == ["ews-1", "ews-3"]
    assert result["skipped"] == 1 and result["status"] == "ok"


def test_logs_contain_no_subject_or_secret(state, caplog):
    mailbox = FakeMailbox([_item(1, subject="Top secret grade appeal", days_ago=1)])
    with caplog.at_level(logging.DEBUG):
        _engine(state, mailbox, FakeUploader()).run_once()
    text = caplog.text
    assert "Top secret grade appeal" not in text and "Body of email" not in text
    assert "hany@guc.edu.eg" not in text


def test_ews_adapter_is_read_only():
    source = Path(mailbox_module.__file__).read_text(encoding="utf-8")
    for forbidden in (".send(", ".delete(", ".move(", ".soft_delete(", "is_read", ".save(", ".copy(", "create_reply"):
        assert forbidden not in source
    public = {name for name in vars(mailbox_module.EwsMailbox) if not name.startswith("_")}
    assert public == {"list_ids", "fetch"}
