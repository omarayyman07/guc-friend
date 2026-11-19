"""GucSourcesService: store CMS/portal data per user and search it (real local embedding model, temp db)."""

import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.guc_sources.database import GucSourcesDatabase
from app.guc_sources.parsers import CmsCourseRef, CmsFileRef, PortalItem
from app.guc_sources.service import GucSourcesService
from app.guc_sources.site_index import SiteIndex
from app.ingestion.embeddings import EmbeddingModel

DATABASE = CmsCourseRef(course_id=126, season_id=70, code="CSEN 501", name="Data Base I")
THEORY = CmsCourseRef(course_id=127, season_id=70, code="CSEN 502", name="Theory of Computation")

QUIZ = PortalItem(
    kind="notification", title="Quiz 7 [Group: Winter 2026 - CSEN 502 - 5MET3 (Lecture)]",
    text="Notification System: Quiz 7 [Group: Winter 2026 - CSEN 502 - 5MET3 (Lecture)]\nFrom: Haytham Osman Ismail\n"
         "Date: 2026-11-18\nDear all, Quiz 7 is going to take place towards the end of the lecture on Monday, "
         "November 23. The quiz covers PDA design.",
    item_date="2026-11-18", course_code="CSEN 502",
)
LECTURE_8 = CmsFileRef(path="/Uploads/70/126/1/l8.pdf", title="Lecture 8 - Relational Calculus",
                       type_label="Lecture slides", week="2026-11-7")
LECTURE_9 = CmsFileRef(path="/Uploads/70/126/2/l9.pdf", title="Lecture 9 - Normalization",
                       type_label="Lecture slides", week="2026-11-14")


@pytest.fixture(scope="module")
def embedding_model():
    return EmbeddingModel()


@pytest.fixture
def make_service(tmp_path, embedding_model):
    def build(site_path=None, model=None):
        return GucSourcesService(
            model or embedding_model, database=GucSourcesDatabase(db_path=tmp_path / "guc.db"),
            site_index=SiteIndex(site_path or tmp_path / "missing_site.db"),
        )
    return build


def write_site(path, embedding_model, pages):
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE site_chunks (url TEXT, title TEXT, chunk_index INTEGER, text TEXT, "
                       "embedding BLOB, content_hash TEXT, crawled_at TEXT)")
    for url, title, text in pages:
        vector = np.asarray(embedding_model.embed_documents([text])[0], dtype=np.float32).tobytes()
        connection.execute("INSERT INTO site_chunks VALUES (?, ?, 0, ?, ?, 'h', '2026-11-19')", (url, title, text, vector))
    connection.commit()
    connection.close()


def test_portal_notification_is_found(make_service):
    service = make_service()
    service.save_portal("a", [QUIZ])
    service.mark_connected("a", "done")
    hits, notes = service.search("a", "When is quiz 7 in theory of computation?")
    assert hits and "November 23" in hits[0].text
    assert hits[0].citation == {"type": "portal", "document": QUIZ.title, "course": "CSEN 502",
                                "received_at": "2026-11-18", "page": None}
    assert hits[0].label.startswith("Portal notification · CSEN 502 · 2026-11-18")
    assert notes == []


def test_guc_search_isolates_users(make_service):
    service = make_service()
    service.save_portal("a", [QUIZ])
    hits, _ = service.search("b", "When is quiz 7 in theory of computation?")
    assert hits == []


def test_guc_search_only_linked_files(make_service):
    service = make_service()
    service.save_cms_file(DATABASE, LECTURE_9, "Normalization: first normal form, BCNF, decomposition into relations.")
    service.link_files("a", [LECTURE_9.path])
    hits_a, _ = service.search("a", "What is BCNF normalization in the database course?")
    hits_b, _ = service.search("b", "What is BCNF normalization in the database course?")
    assert hits_a and hits_a[0].citation["type"] == "cms"
    assert hits_a[0].citation["document"] == "Lecture 9 - Normalization"
    assert hits_a[0].citation["course"] == "CSEN 501" and hits_a[0].citation["week"] == "2026-11-14"
    assert hits_b == []


def test_guc_search_course_code_mismatch_excluded(make_service):
    service = make_service()
    service.save_cms_file(DATABASE, LECTURE_9, "CSEN 501 Normalization: BCNF and decomposition.")
    service.link_files("a", [LECTURE_9.path])
    hits, _ = service.search("a", "What is BCNF normalization in CSEN 401?")
    assert hits == []


def test_cms_announcements_saved_per_user_and_searchable(make_service):
    service = make_service()
    service.save_cms_announcements("a", [(DATABASE, "The deadline for Milestone 2 is November 19th.")])
    hits, _ = service.search("a", "When is the Data Base milestone 2 deadline?")
    assert hits and "November 19" in hits[0].text
    assert service.search("b", "When is the Data Base milestone 2 deadline?")[0] == []


def test_guc_search_stale_note_after_3_days(make_service):
    service = make_service()
    service.save_portal("a", [QUIZ])
    service.database.set_connection("a", "done", at=datetime.now(timezone.utc) - timedelta(days=4))
    _, notes = service.search("a", "When is quiz 7 in theory of computation?")
    assert len(notes) == 1 and "may be out of date" in notes[0]
    service.database.set_connection("a", "done", at=datetime.now(timezone.utc) - timedelta(days=1))
    assert service.search("a", "When is quiz 7 in theory of computation?")[1] == []


def test_guc_search_includes_site_hits_for_anonymous_user_id_none(tmp_path, make_service, embedding_model):
    site = tmp_path / "site.db"
    write_site(site, embedding_model, [
        ("https://www.guc.edu.eg/en/facilities_services/transportation.aspx", "Transportation",
         "GUC buses serve many routes across Cairo and Giza. Bus subscriptions are reserved through the portal."),
    ])
    service = make_service(site_path=site)
    hits, _ = service.search(None, "Is there a GUC bus service?")
    assert hits and hits[0].citation == {"type": "website", "document": "Transportation",
                                         "url": "https://www.guc.edu.eg/en/facilities_services/transportation.aspx",
                                         "page": None}


def test_site_index_missing_file_is_empty(tmp_path):
    assert SiteIndex(tmp_path / "nope.db").chunks() == []


def test_saved_cms_text_is_redacted(make_service):
    service = make_service()
    service.save_cms_file(DATABASE, LECTURE_8, "Lab accounts. Password: SECRET123")
    service.save_cms_announcements("a", [(DATABASE, "Visual Studio account password: SECRET123")])
    service.link_files("a", [LECTURE_8.path])
    stored = [row["text"] for row in service.database.get_user_file_chunks("a")]
    stored += [row["text"] for row in service.database.get_user_chunks("a")]
    assert stored and not any("SECRET123" in text for text in stored)


def test_reconnect_skips_known_files(make_service):
    service = make_service()
    service.save_cms_file(DATABASE, LECTURE_8, "")
    assert LECTURE_8.path in service.database.known_file_paths()


def test_search_accepts_precomputed_vector(make_service, embedding_model):
    class Counting:
        def __init__(self, inner):
            self.inner, self.queries = inner, 0

        def embed_documents(self, texts):
            return self.inner.embed_documents(texts)

        def embed_query(self, query):
            self.queries += 1
            return self.inner.embed_query(query)

    counting = Counting(embedding_model)
    service = make_service(model=counting)
    service.save_portal("a", [QUIZ])
    vector = embedding_model.embed_query("When is quiz 7?")
    hits, _ = service.search("a", "When is quiz 7?", query_vector=vector)
    assert hits and counting.queries == 0


def test_guc_search_never_raises(make_service):
    class Broken:
        def embed_documents(self, texts):
            return [[0.0] * 384 for _ in texts]

        def embed_query(self, query):
            raise RuntimeError("model down")

    service = make_service(model=Broken())
    service.save_portal("a", [QUIZ])
    assert service.search("a", "quiz 7") == ([], [])


def test_status_and_delete_all(make_service):
    service = make_service()
    service.save_portal("a", [QUIZ])
    service.save_cms_file(DATABASE, LECTURE_9, "Normalization")
    service.link_files("a", [LECTURE_9.path])
    service.mark_connected("a", "done")
    status = service.status("a")
    assert status["portal_items"] == 1 and status["cms_files"] == 1 and status["last_status"] == "done"
    service.delete_all("a")
    assert service.status("a")["portal_items"] == 0
    assert service.search("a", "When is quiz 7 in theory of computation?") == ([], [])


TRANSPORT_PAGE = (
    "GUC website: German University in Cairo - Transportation\nGerman University in Cairo offers a unique service "
    "through its transportation fleet that covers greater Cairo and its suburbs. Believing in integrating high quality "
    "services whether on the administrative level or on the academic level, GUC equipped its fleet with internet "
    "service to enjoy commuting across Cairo. Over than, 128 buses of different sizes and capacities tour greater "
    "Cairo 4 times a day to ensure safety and quality service to the GUCians.\nCall 19482 to know more about routes "
    "and meeting points in Greater Cairo"
)


def test_long_website_page_found_with_site_threshold(tmp_path, make_service, embedding_model):
    # Real page text scores ~0.59 for "Is there a bus service?" -- below the CMS/portal floor (0.70),
    # above the website floor (0.58).
    site = tmp_path / "site.db"
    write_site(site, embedding_model, [
        ("https://www.guc.edu.eg/en/facilities_services/transportation.aspx", "Transportation", TRANSPORT_PAGE),
    ])
    service = make_service(site_path=site)
    hits, _ = service.search(None, "Is there a bus service?")
    assert hits and hits[0].citation["type"] == "website"
    assert service.search(None, "What is the capital of France?")[0] == []


def test_website_hit_label_carries_read_date(tmp_path, make_service, embedding_model):
    site = tmp_path / "site.db"
    write_site(site, embedding_model, [
        ("https://www.guc.edu.eg/en/facilities_services/transportation.aspx", "Transportation", TRANSPORT_PAGE),
    ])
    hits, _ = make_service(site_path=site).search(None, "Is there a bus service?")
    assert "read 2026-11-19" in hits[0].label


def test_embedding_pause_scales_with_batch_time(make_service, monkeypatch):
    import app.guc_sources.service as service_module

    pauses = []
    monkeypatch.setattr(service_module.time, "sleep", lambda seconds: pauses.append(seconds))
    clock = {"now": 0.0}
    monkeypatch.setattr(service_module.time, "perf_counter", lambda: clock["now"])

    class Slow:
        def embed_documents(self, texts):
            clock["now"] += 0.5  # each batch "takes" 0.5 s
            return [[0.1] * 384 for _ in texts]

        def embed_query(self, query):
            return [0.1] * 384

    service = make_service(model=Slow())
    service.save_cms_file(DATABASE, LECTURE_9, "word " * 20000)  # several batches
    assert pauses and min(pauses) >= 0.5
