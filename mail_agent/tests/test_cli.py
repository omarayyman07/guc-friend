"""CLI setup/forget and the Task Scheduler definition. No real keyring, GUC server or network."""

import pytest

from guc_mail_agent import cli, credentials
from guc_mail_agent.config import AgentConfig, config_path, state_dir
from guc_mail_agent.mailbox import MailboxAuthError
from guc_mail_agent.scheduler import TASK_NAME, build_task_xml
from guc_mail_agent.state import StateStore


class FakeUploader:
    def __init__(self, base_url, token, client=None):
        self.token = token

    def ping(self):
        return True


class FakeMailbox:
    attempts = 0
    reject = False

    def __init__(self, mailbox_email, username, password, server="mail.guc.edu.eg"):
        FakeMailbox.attempts += 1
        if FakeMailbox.reject:
            raise MailboxAuthError("UnauthorizedError")

    def list_ids(self, start, end):
        return []


@pytest.fixture
def prompts(monkeypatch):
    FakeMailbox.attempts = 0
    FakeMailbox.reject = False
    monkeypatch.setattr(cli, "Uploader", FakeUploader)
    monkeypatch.setattr(cli, "EwsMailbox", FakeMailbox)
    answers = iter(["https://7wayntax4twg.ample.run", "me@student.guc.edu.eg", "", "365"])
    secrets_typed = iter(["my-guc-password", "gfm_tokenvalue"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(secrets_typed))


def test_setup_stores_via_keyring_not_files(prompts, isolated):
    assert cli.main(["setup"]) == 0
    assert credentials.get_password("me@student.guc.edu.eg") == "my-guc-password"
    assert credentials.get_ingest_token() == "gfm_tokenvalue"
    config = AgentConfig.load()
    assert config.username == "me@student.guc.edu.eg" and config.history_days == 365
    for path in (config_path(), *state_dir().rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            assert b"my-guc-password" not in data and b"gfm_tokenvalue" not in data
    assert FakeMailbox.attempts == 1  # exactly one verification sign-in


def test_setup_does_not_store_password_when_guc_rejects_it(prompts, isolated):
    FakeMailbox.reject = True
    assert cli.main(["setup"]) != 0
    assert credentials.get_password("me@student.guc.edu.eg") is None
    assert FakeMailbox.attempts == 1


def test_setup_clears_lockout_and_revoked_flags(prompts, isolated):
    state = StateStore(state_dir() / "state.db")
    state.set_needs_reconnect(True)
    state.set_token_revoked(True)
    assert cli.main(["setup"]) == 0
    state = StateStore(state_dir() / "state.db")
    assert state.needs_reconnect() is False and state.token_revoked() is False


def test_forget_removes_secrets_and_state(prompts, isolated):
    cli.main(["setup"])
    assert cli.main(["forget"]) == 0
    assert isolated.store == {}
    assert not config_path().exists()
    assert not (state_dir() / "state.db").exists()


def test_task_xml_has_restart_and_no_secret(prompts, isolated):
    cli.main(["setup"])
    xml = build_task_xml(r"C:\venv\Scripts\python.exe", r"C:\guc-friend\mail_agent")
    assert "<RestartOnFailure>" in xml and "<Interval>PT1M</Interval>" in xml and "<Count>999</Count>" in xml
    assert "<LogonTrigger>" in xml
    assert r"C:\venv\Scripts\pythonw.exe" in xml and "-m guc_mail_agent run" in xml
    assert r"<WorkingDirectory>C:\guc-friend\mail_agent</WorkingDirectory>" in xml
    assert "my-guc-password" not in xml and "gfm_" not in xml
    assert TASK_NAME == "GUC Friend Mail Agent"
