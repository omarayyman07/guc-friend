"""SQLite store for CMS/portal data: per-user isolation and shared, path-keyed CMS files."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.guc_sources.database import GucSourcesDatabase

VEC = np.ones(4, dtype=np.float32).tobytes()


@pytest.fixture
def db(tmp_path):
    return GucSourcesDatabase(db_path=tmp_path / "guc.db")


def chunk(text, **extra):
    return {"kind": "notification", "title": "T", "item_date": "2026-11-18", "course_code": "CSEN 502",
            "chunk_index": 0, "text": text, "embedding": VEC, **extra}


def file_meta(path, code="CSEN 501"):
    return {"path": path, "course_code": code, "course_name": "Data Base I", "title": "Lecture",
            "type_label": "Lecture slides", "week": "2026-11-21"}


def test_replace_user_chunks_only_touches_that_source(db):
    db.replace_user_chunks("a", "portal", [chunk("old portal")])
    db.replace_user_chunks("a", "cms_announcement", [chunk("announcement")])
    db.replace_user_chunks("a", "portal", [chunk("new portal")])
    texts = sorted(row["text"] for row in db.get_user_chunks("a"))
    assert texts == ["announcement", "new portal"]


def test_user_isolation_chunks(db):
    db.replace_user_chunks("a", "portal", [chunk("A's quiz")])
    db.replace_user_chunks("b", "portal", [chunk("B's quiz")])
    assert [row["text"] for row in db.get_user_chunks("b")] == ["B's quiz"]


def test_user_file_links_isolate_file_chunks(db):
    db.store_file(file_meta("/Uploads/1.pdf"), [("lecture one", VEC)])
    db.store_file(file_meta("/Uploads/2.pdf"), [("lecture two", VEC)])
    db.link_user_files("a", ["/Uploads/1.pdf", "/Uploads/2.pdf"])
    db.link_user_files("b", ["/Uploads/2.pdf"])
    assert [row["text"] for row in db.get_user_file_chunks("b")] == ["lecture two"]
    row = db.get_user_file_chunks("b")[0]
    assert (row["course_code"], row["title"], row["week"]) == ("CSEN 501", "Lecture", "2026-11-21")
    assert len(db.get_user_file_chunks("a")) == 2


def test_store_file_idempotent(db):
    db.store_file(file_meta("/Uploads/1.pdf"), [("one", VEC), ("two", VEC)])
    db.store_file(file_meta("/Uploads/1.pdf"), [("one", VEC), ("two", VEC)])
    db.link_user_files("a", ["/Uploads/1.pdf"])
    assert len(db.get_user_file_chunks("a")) == 2
    assert db.known_file_paths() == {"/Uploads/1.pdf"}


def test_known_file_paths_includes_files_with_no_text(db):
    db.store_file(file_meta("/Uploads/scan.pdf"), [])
    assert "/Uploads/scan.pdf" in db.known_file_paths()


def test_link_user_files_replaces_set(db):
    db.store_file(file_meta("/Uploads/1.pdf"), [("one", VEC)])
    db.store_file(file_meta("/Uploads/2.pdf"), [("two", VEC)])
    db.link_user_files("a", ["/Uploads/1.pdf"])
    db.link_user_files("a", ["/Uploads/2.pdf"])
    assert [row["text"] for row in db.get_user_file_chunks("a")] == ["two"]


def test_delete_user_removes_personal_rows_keeps_shared_files(db):
    db.store_file(file_meta("/Uploads/1.pdf"), [("one", VEC)])
    db.link_user_files("a", ["/Uploads/1.pdf"])
    db.link_user_files("b", ["/Uploads/1.pdf"])
    db.replace_user_chunks("a", "portal", [chunk("A's quiz")])
    db.set_connection("a", "done")
    counts = db.delete_user("a")
    assert counts["chunks"] == 1 and counts["file_links"] == 1
    assert db.get_user_chunks("a") == [] and db.get_user_file_chunks("a") == []
    assert db.get_connection("a") is None
    assert [row["text"] for row in db.get_user_file_chunks("b")] == ["one"]


def test_delete_unlinked_files(db):
    db.store_file(file_meta("/Uploads/1.pdf"), [("one", VEC)])
    db.store_file(file_meta("/Uploads/2.pdf"), [("two", VEC)])
    db.link_user_files("a", ["/Uploads/2.pdf"])
    assert db.delete_unlinked_files(min_age_seconds=0) == 1
    assert db.known_file_paths() == {"/Uploads/2.pdf"}


def test_connection_roundtrip(db):
    assert db.get_connection("a") is None
    db.set_connection("a", "done")
    connection = db.get_connection("a")
    assert connection["last_status"] == "done"
    stamped = datetime.fromisoformat(connection["last_connect_at"])
    assert datetime.now(timezone.utc) - stamped < timedelta(minutes=1)


def test_set_connection_accepts_explicit_time(db):
    old = datetime.now(timezone.utc) - timedelta(days=4)
    db.set_connection("a", "done", at=old)
    assert datetime.fromisoformat(db.get_connection("a")["last_connect_at"]) == old


def test_counts(db):
    db.replace_user_chunks("a", "portal", [chunk("x"), chunk("y")])
    db.store_file(file_meta("/Uploads/1.pdf"), [("one", VEC)])
    db.link_user_files("a", ["/Uploads/1.pdf"])
    assert db.counts("a") == {"portal_items": 2, "cms_files": 1}


def test_linked_paths(db):
    db.store_file(file_meta("/Uploads/1.pdf"), [])
    db.link_user_files("a", ["/Uploads/1.pdf", "/Uploads/2.pdf"])
    db.link_user_files("b", ["/Uploads/3.pdf"])
    assert sorted(db.linked_paths("a")) == ["/Uploads/1.pdf", "/Uploads/2.pdf"]


def test_delete_unlinked_files_spares_files_a_running_connect_just_stored(db):
    db.store_file(file_meta("/Uploads/new.pdf"), [("fresh", VEC)])
    assert db.delete_unlinked_files(min_age_seconds=1800) == 0
    with db._connect() as connection:
        connection.execute("UPDATE guc_cms_files SET stored_at = '2020-01-01T00:00:00+00:00'")
        connection.commit()
    assert db.delete_unlinked_files(min_age_seconds=1800) == 1
