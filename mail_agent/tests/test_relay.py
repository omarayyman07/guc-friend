"""Import relay worker + relay CLI. Fake mailbox and fake GUC Friend client: no network, no real keyring."""

import hashlib
import logging
from datetime import datetime, timedelta, timezone

import pytest

from guc_mail_agent import cli, credentials
from guc_mail_agent.config import RelayConfig
from guc_mail_agent.mailbox import MailboxAuthError, MailboxError, MailboxItem
from guc_mail_agent.relay import JobGone, PayloadRejected, RelayWorker
from guc_mail_agent.scheduler import RELAY_TASK_NAME, build_task_xml

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)


def _item(n, days_ago):
    return MailboxItem(
        external_id=f"id-{n}",
        subject=f"Subject {n}",
        sender_name="Dr. X",
        sender_email="x@guc.edu.eg",
        received_at=NOW - timedelta(days=days_ago),
        body_text=f"Body {n}",
    )


class FakeMailbox:
    created = []

    def __init__(self, items, auth_error=False, mailbox_error=False):
        self.items = {item.external_id: item for item in items}
        self.auth_error = auth_error
        self.mailbox_error = mailbox_error
        self.ranges = []

    def list_ids(self, start, end):
        if self.mailbox_error:
            raise MailboxError("ConnectTimeout")
        self.ranges.append((start, end))
        found = [item for item in self.items.values() if start <= item.received_at < end]
        return [(item.external_id, item.received_at) for item in sorted(found, key=lambda i: i.received_at)]

    def fetch(self, ids):
        return [self.items[item_id] for item_id in ids]


class FakeClient:
    def __init__(self, reject_ids=(), gone=False):
        self.uploads = []
        self.finished = []
        self.reject_ids = set(reject_ids)
        self.gone = gone

    def upload(self, job_id, emails):
        if self.gone:
            raise JobGone()
        if len(emails) > 1 and any(e["external_id"] in self.reject_ids for e in emails):
            raise PayloadRejected("422")
        if emails[0]["external_id"] in self.reject_ids:
            raise PayloadRejected("422")
        self.uploads.append((job_id, [e["external_id"] for e in emails]))
        return {"accepted": len(emails), "duplicates": 0}

    def finish(self, job_id, ok, error=None):
        self.finished.append((job_id, ok, error))


def _job(months=3, password="student-secret"):
    return {"id": "job-1", "guc_email": "s@student.guc.edu.eg", "username": "s@student.guc.edu.eg",
            "password": password, "months": months}


def _worker(mailbox, client, seen=None):
    def factory(email, username, password, server):
        if seen is not None:
            seen.append(password)
        if mailbox.auth_error:
            raise MailboxAuthError("UnauthorizedError")
        return mailbox
    return RelayWorker(client, mailbox_factory=factory, now=lambda: NOW)


def test_imports_only_the_requested_months_newest_first():
    mailbox = FakeMailbox([_item(1, 10), _item(2, 50), _item(3, 85), _item(4, 120)])
    client = FakeClient()
    seen = []

    assert _worker(mailbox, client, seen).run_job(_job(months=3)) == "done"

    uploaded = [i for _, ids in client.uploads for i in ids]
    assert uploaded == ["id-1", "id-2", "id-3"]  # 120 days ago is outside 3 months
    assert client.finished == [("job-1", True, None)]
    assert seen == ["student-secret"]


def test_password_is_removed_from_the_job():
    job = _job()
    _worker(FakeMailbox([]), FakeClient()).run_job(job)
    assert "password" not in job


def test_wrong_password_reports_once_and_never_retries():
    mailbox = FakeMailbox([_item(1, 1)], auth_error=True)
    client = FakeClient()
    seen = []

    assert _worker(mailbox, client, seen).run_job(_job()) == "wrong_password"
    assert seen == ["student-secret"]  # exactly one sign-in attempt
    assert client.finished == [("job-1", False, "wrong_password")]
    assert client.uploads == []


def test_unreachable_mail_server_is_reported():
    client = FakeClient()
    assert _worker(FakeMailbox([], mailbox_error=True), client).run_job(_job()) == "mailbox_unreachable"
    assert client.finished == [("job-1", False, "mailbox_unreachable")]


def test_one_rejected_email_does_not_sink_the_import():
    client = FakeClient(reject_ids={"id-2"})
    mailbox = FakeMailbox([_item(1, 1), _item(2, 2), _item(3, 3)])
    assert _worker(mailbox, client).run_job(_job()) == "done"
    uploaded = [i for _, ids in client.uploads for i in ids]
    assert sorted(uploaded) == ["id-1", "id-3"]


def test_cancelled_job_stops_quietly():
    client = FakeClient(gone=True)
    assert _worker(FakeMailbox([_item(1, 1)]), client).run_job(_job()) == "cancelled"
    assert client.finished == []


def test_logs_never_contain_password_or_addresses(caplog):
    caplog.set_level(logging.DEBUG)
    _worker(FakeMailbox([_item(1, 1)]), FakeClient()).run_job(_job())
    _worker(FakeMailbox([], auth_error=True), FakeClient()).run_job(_job())
    assert "student-secret" not in caplog.text
    assert "s@student.guc.edu.eg" not in caplog.text
    assert "Subject 1" not in caplog.text


# ---- CLI ----------------------------------------------------------------


def test_relay_setup_stores_token_in_keyring_and_hash_in_config(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt="": "https://7wayntax4twg.ample.run")

    assert cli.cmd_relay_setup() == 0

    token = credentials.get_relay_token()
    assert token and token.startswith("gfr_")
    config = RelayConfig.load()
    assert config.token_sha256 == hashlib.sha256(token.encode()).hexdigest()
    output = capsys.readouterr().out
    assert config.token_sha256 in output
    assert token not in output


def test_relay_setup_refuses_plain_http(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt="": "http://example.com")
    assert cli.cmd_relay_setup() == 2
    assert credentials.get_relay_token() is None


def test_relay_without_setup_exits_cleanly(capsys):
    assert cli.cmd_relay() == 2


def test_relay_task_runs_the_relay_command():
    xml = build_task_xml(r"C:\venv\Scripts\python.exe", r"C:\guc-friend\mail_agent", "relay", "Relay task")
    assert "-m guc_mail_agent relay</Arguments>" in xml
    assert "pythonw.exe" in xml
    assert RELAY_TASK_NAME != "GUC Friend Mail Agent"


def test_task_names_the_current_user_so_no_admin_is_needed():
    # A LogonTrigger without a UserId means "any user", which Windows only lets admins create.
    xml = build_task_xml(r"C:\venv\Scripts\python.exe", r"C:\x", "relay", "Relay task", user_id=r"PC\student")
    assert xml.count(r"<UserId>PC\student</UserId>") == 2
