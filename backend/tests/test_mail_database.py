"""MailDatabase: per-user mail storage + hashed, revocable ingest tokens. Pure SQLite, temp db."""

import numpy as np
import pytest

from app.mail.database import MailDatabase
from app.mail.tokens import hash_token


@pytest.fixture
def db(tmp_path):
    return MailDatabase(db_path=tmp_path / "mail.db")


def _emb():
    return np.ones(4, dtype=np.float32).tobytes()


def _insert(db, user_id, external_id, subject="Quiz moved"):
    return db.insert_message(
        user_id, external_id, subject, "Dr. Sender", "sender@guc.edu.eg",
        "2026-11-01T10:00:00+00:00", [("body", f"{subject} text", _emb())],
    )


def test_token_shown_once_stored_hashed(db, tmp_path):
    token = db.create_token("user-a")
    assert token.startswith("gfm_")
    raw = (tmp_path / "mail.db").read_bytes()
    assert token.encode() not in raw
    assert hash_token(token).encode() in raw
    assert db.resolve_token(token) == "user-a"


def test_new_token_revokes_old(db):
    first = db.create_token("user-a")
    second = db.create_token("user-a")
    assert db.resolve_token(first) is None
    assert db.resolve_token(second) == "user-a"


def test_revoked_token_does_not_resolve(db):
    token = db.create_token("user-a")
    assert db.revoke_tokens("user-a") == 1
    assert db.resolve_token(token) is None
    assert db.resolve_token("gfm_not-a-real-token") is None
    assert db.token_info("user-a") is None


def test_insert_dedupes_by_external_id(db):
    assert _insert(db, "user-a", "ews-1") is True
    assert _insert(db, "user-a", "ews-1") is False
    assert db.stats("user-a")["message_count"] == 1
    # Same external id for a different user is a different message.
    assert _insert(db, "user-b", "ews-1") is True


def test_user_b_cannot_see_user_a_chunks(db):
    _insert(db, "user-a", "ews-1", subject="Secret A")
    chunks_b = db.get_chunks("user-b")
    assert chunks_b == []
    chunks_a = db.get_chunks("user-a")
    assert len(chunks_a) == 1 and chunks_a[0]["subject"] == "Secret A"


def test_delete_all_only_affects_owner(db):
    _insert(db, "user-a", "ews-1")
    _insert(db, "user-a", "ews-2")
    _insert(db, "user-b", "ews-9")
    assert db.delete_all("user-a") == 2
    assert db.get_chunks("user-a") == []
    assert db.stats("user-a")["message_count"] == 0
    assert db.stats("user-b")["message_count"] == 1
