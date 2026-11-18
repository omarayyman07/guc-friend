"""
Agent -> real GUC Friend backend (FastAPI app over HTTP via TestClient),
fake mailbox. Needs the backend's dependencies, so run it with the
backend venv:

    ..\\.venv\\Scripts\\python -m pytest tests\\test_end_to_end.py

It is skipped automatically in the agent's own (lighter) venv.
"""

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND))
pytest.importorskip("fastapi")

from guc_mail_agent.config import AgentConfig  # noqa: E402
from guc_mail_agent.mailbox import MailboxItem  # noqa: E402
from guc_mail_agent.state import StateStore  # noqa: E402
from guc_mail_agent.sync import SyncEngine  # noqa: E402
from guc_mail_agent.uploader import TokenRevoked, Uploader  # noqa: E402

NOW = datetime.now(timezone.utc)


class OneEmailMailbox:
    def __init__(self):
        self.item = MailboxItem(
            "ews-e2e-1", "MATH 404 midterm room change", "Dr. Amr", "amr@guc.edu.eg",
            NOW - timedelta(hours=2), "The MATH 404 midterm moves to hall H14 on Thursday.", [],
        )

    def list_ids(self, start, end):
        return [(self.item.external_id, self.item.received_at)] if start <= self.item.received_at < end else []

    def fetch(self, ids):
        return [self.item]


@pytest.fixture
def backend(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app, auth_service, mail_service

    email = f"agent-e2e-{uuid.uuid4().hex[:8]}@guc-friend.test"
    user = auth_service.register(email, "agent-e2e-password-1")
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", {email})
    token = mail_service.database.create_token(user.id)

    yield TestClient(app), mail_service, user.id, token

    mail_service.delete_all(user.id)
    mail_service.database.revoke_tokens(user.id)


def test_end_to_end_into_backend(backend, tmp_path):
    client, mail_service, user_id, token = backend
    config = AgentConfig("http://localhost", "s@student.guc.edu.eg", "s@student.guc.edu.eg")
    uploader = Uploader(config.base_url, token, client=client)

    assert uploader.ping() is True

    state = StateStore(tmp_path / "state.db")
    engine = SyncEngine(config, state, OneEmailMailbox, uploader)

    assert engine.run_once()["uploaded"] == 1
    assert engine.run_once()["uploaded"] == 0  # incremental: nothing new, nothing re-sent

    context = mail_service.search(user_id, "Where is the MATH 404 midterm?")
    assert "H14" in context.context_text
    assert context.citations[0]["document"] == "MATH 404 midterm room change"


def test_revoked_token_is_reported(backend, tmp_path):
    client, mail_service, user_id, token = backend
    mail_service.database.revoke_tokens(user_id)
    uploader = Uploader("http://localhost", token, client=client)
    with pytest.raises(TokenRevoked):
        uploader.ping()


def test_website_import_through_relay_into_backend(monkeypatch):
    """Student submits GUC sign-in on the site -> relay claims it -> imports -> student's mail is searchable."""

    from fastapi.testclient import TestClient

    import app.main as main_module
    from app.auth.dependencies import get_current_user
    from app.mail.relay import ImportRelay, generate_relay_token, hash_relay_token

    from guc_mail_agent.relay import RelayClient, RelayWorker

    app = main_module.app
    mail_service = main_module.mail_service
    email = f"relay-e2e-{uuid.uuid4().hex[:8]}@guc-friend.test"
    user = main_module.auth_service.register(email, "relay-e2e-password-1")
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", {email})

    relay_token = generate_relay_token()
    monkeypatch.setattr(main_module, "import_relay", ImportRelay(token_sha256=hash_relay_token(relay_token)))
    app.dependency_overrides[get_current_user] = lambda: main_module.auth_service.get_user(user.id)
    seen_passwords = []

    def mailbox_factory(guc_email, username, password, server):
        seen_passwords.append(password)
        return OneEmailMailbox()

    try:
        client = TestClient(app)
        worker = RelayWorker(RelayClient("http://localhost", relay_token, client=client), mailbox_factory=mailbox_factory)

        assert worker.client.claim(wait_seconds=0) is None  # relay online
        started = client.post("/mail/import", json={"guc_email": "s@student.guc.edu.eg", "password": "pw-123"})
        assert started.status_code == 202

        assert worker.serve_once() == "done"
        assert seen_passwords == ["pw-123"]

        job = client.get("/mail/import").json()["job"]
        assert job["status"] == "done" and job["imported"] == 1
        assert "H14" in mail_service.search(user.id, "Where is the MATH 404 midterm?").context_text
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        mail_service.delete_all(user.id)
