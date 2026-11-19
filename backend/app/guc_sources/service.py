"""
GucSourcesService -- the one interface the connect job, the API and the
orchestrator use for CMS, portal and public-website evidence.

Search mirrors MailService: an in-process numpy cosine scan, cached per
user (that user's portal items + CMS announcements + the CMS files their
own course pages listed) plus one shared cache of the website index. The
relevance rules are mail's (similarity floor, a shared keyword unless the
match is strong, course-code mismatch always excludes). search() never
raises into the answer path.

Embedding during a connect runs in small batches with a short sleep in
between, so a background connect never starves live answers on the
1-vCPU server.
"""

import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np

from ..config import GUC_MIN_RELEVANCE, GUC_SITE_MIN_RELEVANCE, GUC_STALE_DAYS, GUC_TOP_K, SITE_INDEX_PATH
from ..mail.service import STRONG_MATCH, _chunk_text, _content_terms, _course_codes, _shares_term
from ..observability.logging import get_logger
from ..personal_evidence import SourceHit
from .database import GucSourcesDatabase
from .extract import redact_credentials
from .parsers import CmsCourseRef, CmsFileRef, PortalItem
from .site_index import SiteIndex

logger = get_logger("guc_sources")

EMBED_BATCH = 16
EMBED_PAUSE_SECONDS = 0.02

_PORTAL_LABELS = {
    "notification": "Portal notification",
    "schedule": "Portal schedule",
    "grades": "Portal grades",
    "attendance": "Portal attendance",
    "exam_seat": "Portal exam seat",
    "registration": "Portal registered courses",
}


def _vectors(rows: list[dict]) -> np.ndarray:
    if not rows:
        return np.zeros((0, 0), dtype=np.float32)
    matrix = np.vstack([np.frombuffer(row["embedding"], dtype=np.float32) for row in rows])
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


class GucSourcesService:

    def __init__(self, embedding_model, database: GucSourcesDatabase | None = None, site_index: SiteIndex | None = None):
        self._embedding_model = embedding_model
        self.database = database or GucSourcesDatabase()
        self.site_index = site_index or SiteIndex(SITE_INDEX_PATH)
        self._cache: dict[str, tuple[list[dict], np.ndarray]] = {}
        self._site: tuple[list[dict], np.ndarray] | None = None
        self._lock = threading.Lock()

    # ---- gate -----------------------------------------------------------

    def is_allowed(self, user_email: str | None) -> bool:
        from ..config import MAIL_SYNC_ALLOWED_EMAILS

        return bool(user_email) and user_email.strip().lower() in MAIL_SYNC_ALLOWED_EMAILS

    # ---- store ----------------------------------------------------------

    def _embed(self, texts: list[str]) -> list[bytes]:
        # After each batch, pause for as long as the batch took (at least
        # EMBED_PAUSE_SECONDS): a background connect then uses at most about
        # half of the server's single CPU, and live answers keep the rest.
        out: list[bytes] = []
        for start in range(0, len(texts), EMBED_BATCH):
            batch = texts[start:start + EMBED_BATCH]
            began = time.perf_counter()
            out.extend(np.asarray(v, dtype=np.float32).tobytes() for v in self._embedding_model.embed_documents(batch))
            if start + EMBED_BATCH < len(texts):
                time.sleep(max(EMBED_PAUSE_SECONDS, time.perf_counter() - began))
        return out

    def _invalidate(self, user_id: str) -> None:
        with self._lock:
            self._cache.pop(user_id, None)

    def save_portal(self, user_id: str, items: list[PortalItem]) -> int:
        pieces = []
        for item in items:
            for index, chunk in enumerate(_chunk_text(redact_credentials(item.text))):
                pieces.append({"kind": item.kind, "title": item.title, "item_date": item.item_date,
                               "course_code": item.course_code, "chunk_index": index, "text": chunk})
        for piece, vector in zip(pieces, self._embed([p["text"] for p in pieces])):
            piece["embedding"] = vector
        self.database.replace_user_chunks(user_id, "portal", pieces)
        self._invalidate(user_id)
        return len(items)

    def save_cms_announcements(self, user_id: str, items: list[tuple[CmsCourseRef, str]]) -> int:
        pieces = []
        for course, text in items:
            header = f"CMS announcements, {course.code} {course.name}".strip()
            for index, chunk in enumerate(_chunk_text(redact_credentials(text))):
                pieces.append({"kind": "announcement", "title": f"{course.code} announcements", "item_date": None,
                               "course_code": course.code, "chunk_index": index, "text": f"{header}\n{chunk}"})
        for piece, vector in zip(pieces, self._embed([p["text"] for p in pieces])):
            piece["embedding"] = vector
        self.database.replace_user_chunks(user_id, "cms_announcement", pieces)
        self._invalidate(user_id)
        return len(items)

    def save_cms_file(self, course: CmsCourseRef, file: CmsFileRef, text: str) -> None:
        header = (f"CMS {course.code} {course.name} | Week {file.week} | "
                  f"{file.title} ({file.type_label})").strip()
        chunks = [f"{header}\n{chunk}" for chunk in _chunk_text(redact_credentials(text))]
        meta = {"path": file.path, "course_code": course.code, "course_name": course.name, "title": file.title,
                "type_label": file.type_label, "week": file.week}
        self.database.store_file(meta, list(zip(chunks, self._embed(chunks))))

    def link_files(self, user_id: str, paths: list[str]) -> None:
        self.database.link_user_files(user_id, paths)
        self._invalidate(user_id)

    def mark_connected(self, user_id: str, status: str) -> None:
        self.database.set_connection(user_id, status)

    # ---- search ---------------------------------------------------------

    def _load_user(self, user_id: str) -> tuple[list[dict], np.ndarray]:
        with self._lock:
            cached = self._cache.get(user_id)
        if cached is not None:
            return cached
        rows = [dict(row, source="portal" if row["source"] == "portal" else "cms_announcement")
                for row in self.database.get_user_chunks(user_id)]
        rows += [dict(row, source="cms_file") for row in self.database.get_user_file_chunks(user_id)]
        entry = (rows, _vectors(rows))
        with self._lock:
            self._cache[user_id] = entry
        return entry

    def _load_site(self) -> tuple[list[dict], np.ndarray]:
        if self._site is None:
            rows = [dict(row, source="website") for row in self.site_index.chunks()]
            self._site = (rows, _vectors(rows))
        return self._site

    @staticmethod
    def _hit(row: dict, score: float) -> SourceHit:
        source = row["source"]
        if source == "website":
            read = (row.get("crawled_at") or "")[:10]
            label = f"GUC website · {row['title']}" + (f" · read {read}" if read else "")
            return SourceHit(score=score, source="website", text=row["text"], label=label,
                             citation={"type": "website", "document": row["title"], "url": row["url"], "page": None})
        if source == "cms_file":
            return SourceHit(
                score=score, source="cms", text=row["text"],
                label=f"CMS · {row['course_code']} · Week {row['week']} · {row['title']} ({row['type_label']})",
                citation={"type": "cms", "document": row["title"], "course": row["course_code"],
                          "week": row["week"], "page": None},
            )
        if source == "cms_announcement":
            return SourceHit(
                score=score, source="cms", text=row["text"], label=f"CMS announcements · {row['course_code']}",
                citation={"type": "cms", "document": row["title"], "course": row["course_code"],
                          "week": None, "page": None},
            )
        label = " · ".join(p for p in (_PORTAL_LABELS.get(row["kind"], "Portal"), row["course_code"], row["item_date"]) if p)
        return SourceHit(
            score=score, source="portal", text=row["text"], label=label,
            citation={"type": "portal", "document": row["title"], "course": row["course_code"],
                      "received_at": row["item_date"], "page": None},
        )

    def _stale_note(self, user_id: str) -> str | None:
        connection = self.database.get_connection(user_id)
        if not connection:
            return None
        when = datetime.fromisoformat(connection["last_connect_at"])
        if datetime.now(timezone.utc) - when <= timedelta(days=GUC_STALE_DAYS):
            return None
        return (f"The student's CMS/portal data is from their last GUC connect on {when.date().isoformat()}; "
                "if you use it, say it may be out of date.")

    def search(self, user_id: str | None, query: str, query_vector=None) -> tuple[list[SourceHit], list[str]]:
        try:
            if not query.strip():
                return [], []
            user_rows, user_matrix = self._load_user(user_id) if user_id else ([], np.zeros((0, 0), dtype=np.float32))
            site_rows, site_matrix = self._load_site()
            if not user_rows and not site_rows:
                return [], []

            if query_vector is None:
                query_vector = self._embedding_model.embed_query(query)
            vector = np.asarray(query_vector, dtype=np.float32)
            vector = vector / (np.linalg.norm(vector) or 1.0)
            query_terms, query_codes = _content_terms(query), _course_codes(query)

            hits: list[SourceHit] = []
            per_kind: dict[str, int] = {}
            for rows, matrix, floor in ((user_rows, user_matrix, GUC_MIN_RELEVANCE),
                                        (site_rows, site_matrix, GUC_SITE_MIN_RELEVANCE)):
                if not rows:
                    continue
                scores = matrix @ vector
                for index in np.argsort(-scores):
                    score = float(scores[index])
                    if score < floor:
                        break
                    row = rows[index]
                    hit_kind = "cms" if row["source"].startswith("cms") else row["source"]
                    if per_kind.get(hit_kind, 0) >= GUC_TOP_K:
                        continue
                    chunk_codes = _course_codes(row["text"])
                    if query_codes and chunk_codes and not (query_codes & chunk_codes):
                        continue
                    if score < STRONG_MATCH and not _shares_term(query_terms, _content_terms(row["text"])):
                        continue
                    hits.append(self._hit(row, score))
                    per_kind[hit_kind] = per_kind.get(hit_kind, 0) + 1

            hits.sort(key=lambda hit: hit.score, reverse=True)
            notes = []
            if user_id and any(hit.source in ("cms", "portal") for hit in hits):
                note = self._stale_note(user_id)
                if note:
                    notes.append(note)
            logger.info("guc_search_completed", extra={"hits": len(hits)})
            return hits, notes
        except Exception as error:
            logger.error("guc_search_failed", extra={"error_class": type(error).__name__})
            return [], []

    # ---- status / delete -----------------------------------------------

    def status(self, user_id: str) -> dict:
        connection = self.database.get_connection(user_id) or {}
        return {
            "last_connect_at": connection.get("last_connect_at"),
            "last_status": connection.get("last_status"),
            **self.database.counts(user_id),
        }

    def delete_all(self, user_id: str) -> dict:
        counts = self.database.delete_user(user_id)
        self.database.delete_unlinked_files()
        self._invalidate(user_id)
        logger.info("guc_data_deleted", extra={"chunks": counts["chunks"]})
        return counts
