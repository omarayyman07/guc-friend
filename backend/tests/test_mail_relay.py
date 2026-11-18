"""Website import via the relay: job lifecycle, password wiping, relay auth, isolation. No Groq, no GUC."""

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app, mail_service
from app.mail.relay import (
    QUEUE_TIMEOUT_SECONDS,
    ImportBusy,
    ImportRelay,
    generate_relay_token,
    hash_relay_token,
)
from tests.conftest import TEST_USER, TEST_USER_ID

client = TestClient(app)

EMAIL = {
    "external_id": "ews-relay-1",
    "subject": "CSEN 401 Quiz 2 rescheduled",
    "sender_name": "Dr. Hany",
    "sender_email": "hany@guc.edu.eg",
    "received_at": "2026-11-03T09:30:00Z",
    "body_text": "Quiz 2 for CSEN 401 is moved to Sunday 9 November at 10:00 in room C7.301.",
    "attachments": [],
}


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


# ---- ImportRelay unit tests ------------------------------------------


def test_claim_hands_over_password_once_and_wipes_it():
    clock = Clock()
    relay = ImportRelay(token_sha256="x", clock=clock)
    job = relay.submit("u1", "s@student.guc.edu.eg", "s@student.guc.edu.eg", "hunter2", 3)

    claimed = relay.claim()
    assert claimed["password"] == "hunter2" and claimed["months"] == 3
    assert job.password is None
    assert "hunter2" not in repr(job)
    assert relay.claim() is None
    assert relay.latest_for_user("u1")["status"] == "running"
    assert "password" not in relay.latest_for_user("u1")


def test_unclaimed_job_fails_and_password_is_wiped():
    clock = Clock()
    relay = ImportRelay(token_sha256="x", clock=clock)
    job = relay.submit("u1", "a@b", "a@b", "pw", 3)
    clock.now += QUEUE_TIMEOUT_SECONDS + 1

    status = relay.latest_for_user("u1")
    assert status["status"] == "failed" and status["error"] == "helper_offline"
    assert job.password is None
    assert relay.claim() is None


def test_one_active_import_per_user_and_users_are_isolated():
    relay = ImportRelay(token_sha256="x", clock=Clock())
    relay.submit("u1", "a@b", "a@b", "pw", 3)
    with pytest.raises(ImportBusy):
        relay.submit("u1", "a@b", "a@b", "pw", 3)
    relay.submit("u2", "c@d", "c@d", "pw2", 1)
    assert relay.latest_for_user("u1")["guc_email"] == "a@b"
    assert relay.latest_for_user("u2")["guc_email"] == "c@d"
    assert relay.latest_for_user("u3") is None


def test_finish_records_counts_and_errors():
    relay = ImportRelay(token_sha256="x", clock=Clock())
    job = relay.submit("u1", "a@b", "a@b", "pw", 3)
    relay.claim()
    relay.record_upload(job.id, 5, 2)
    assert relay.finish(job.id, ok=False, error="wrong_password")
    status = relay.latest_for_user("u1")
    assert status["status"] == "failed" and status["imported"] == 5 and status["already_imported"] == 2
    assert "rejected" in status["error_message"]
    assert not relay.finish(job.id, ok=True)  # already finished


def test_relay_token_verification():
    token = generate_relay_token()
    relay = ImportRelay(token_sha256=hash_relay_token(token))
    assert relay.verify_token(token)
    assert not relay.verify_token(token + "x")
    assert not relay.verify_token("gfm_" + token[4:])
    assert not ImportRelay(token_sha256="").verify_token(token)


def test_online_tracks_recent_polls():
    clock = Clock()
    relay = ImportRelay(token_sha256="x", clock=clock)
    assert not relay.online()
    relay.claim()
    assert relay.online()
    clock.now += 61
    assert not relay.online()


# ---- API --------------------------------------------------------------


@pytest.fixture
def relay_env(monkeypatch):
    """Allowlists the test user, installs a fresh relay with a known token, cleans up mail afterwards."""

    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", {TEST_USER.email.lower()})
    token = generate_relay_token()
    relay = ImportRelay(token_sha256=hash_relay_token(token))
    monkeypatch.setattr(main_module, "import_relay", relay)
    yield {"relay": relay, "headers": {"Authorization": f"Bearer {token}"}}
    mail_service.delete_all(TEST_USER_ID)


def _poll(headers, wait=0):
    return client.post("/mail/relay/claim", json={"wait_seconds": wait}, headers=headers)


def test_import_refused_when_helper_offline(relay_env):
    response = client.post("/mail/import", json={"guc_email": "s@student.guc.edu.eg", "password": "pw"})
    assert response.status_code == 503
    assert "offline" in response.json()["error"]["message"]


def test_import_refused_when_not_configured(monkeypatch):
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", {TEST_USER.email.lower()})
    monkeypatch.setattr(main_module, "import_relay", ImportRelay(token_sha256=""))
    response = client.post("/mail/import", json={"guc_email": "s@student.guc.edu.eg", "password": "pw"})
    assert response.status_code == 503


def test_import_requires_allowlist(monkeypatch):
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", set())
    response = client.post("/mail/import", json={"guc_email": "s@student.guc.edu.eg", "password": "pw"})
    assert response.status_code == 403


def test_relay_routes_require_relay_token(relay_env):
    assert _poll({}).status_code == 401
    assert _poll({"Authorization": "Bearer gfr_wrong"}).status_code == 401
    assert client.post("/mail/relay/jobs/x/finish", json={"ok": True}).status_code == 401


def test_full_import_flow(relay_env):
    headers = relay_env["headers"]
    assert _poll(headers).json() == {"job": None}  # relay comes online

    status = client.get("/mail/status").json()
    assert status["import_available"] is True and status["import_helper_online"] is True

    started = client.post(
        "/mail/import", json={"guc_email": "S@student.guc.edu.eg", "password": "secret-pw", "months": 3}
    )
    assert started.status_code == 202
    assert started.json()["status"] == "queued"
    assert "secret-pw" not in started.text

    assert client.post("/mail/import", json={"guc_email": "s@x.eg", "password": "pw"}).status_code == 409

    job = _poll(headers).json()["job"]
    assert job["password"] == "secret-pw"
    assert job["guc_email"] == "s@student.guc.edu.eg" and job["username"] == "s@student.guc.edu.eg"

    uploaded = client.post(f"/mail/relay/jobs/{job['id']}/emails", json={"emails": [EMAIL]}, headers=headers)
    assert uploaded.json() == {"accepted": 1, "duplicates": 0}
    assert client.post(f"/mail/relay/jobs/{job['id']}/finish", json={"ok": True}, headers=headers).status_code == 200

    done = client.get("/mail/import").json()["job"]
    assert done["status"] == "done" and done["imported"] == 1
    assert "secret-pw" not in client.get("/mail/import").text
    assert mail_service.status(TEST_USER_ID)["message_count"] == 1

    # A finished job can't receive more email.
    late = client.post(f"/mail/relay/jobs/{job['id']}/emails", json={"emails": [EMAIL]}, headers=headers)
    assert late.status_code == 404


def test_delete_all_cancels_running_import(relay_env):
    headers = relay_env["headers"]
    _poll(headers)
    client.post("/mail/import", json={"guc_email": "s@student.guc.edu.eg", "password": "pw"})
    job = _poll(headers).json()["job"]

    client.delete("/mail")

    refill = client.post(f"/mail/relay/jobs/{job['id']}/emails", json={"emails": [EMAIL]}, headers=headers)
    assert refill.status_code == 404
    assert mail_service.status(TEST_USER_ID)["message_count"] == 0
