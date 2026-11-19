"""
Measures what GUC sources add to a question (2026-11-19 speed guardrails):

1. Time of the personal-evidence step (email + CMS + portal + website
   search, one shared query embedding) with an empty GUC store vs a
   realistic full one: 7 courses x 70 files x 10 chunks, 60 portal
   notifications, and the real shipped site index (or 400 synthetic chunks).
2. (Prompt size is measured end to end by scripts/measure_guc_prompt.py.)

No Groq, no network. Run from backend/:  python scripts/measure_guc_overhead.py
"""

import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import BASE_DIR  # noqa: E402
from app.guc_sources.database import GucSourcesDatabase  # noqa: E402
from app.guc_sources.parsers import CmsCourseRef, CmsFileRef, PortalItem  # noqa: E402
from app.guc_sources.service import GucSourcesService  # noqa: E402
from app.guc_sources.site_index import SiteIndex  # noqa: E402
from app.ingestion.embeddings import EmbeddingModel  # noqa: E402
from app.mail.database import MailDatabase  # noqa: E402
from app.mail.models import IngestBatch, IngestEmail  # noqa: E402
from app.mail.service import MailService  # noqa: E402
from app.personal_evidence import merge_personal_evidence  # noqa: E402

QUESTIONS = [
    "When is quiz 7 in theory of computation?", "What's in lecture 8 of the database course?",
    "Where is my MATH 501 tutorial on Saturday?", "When is the milestone 2 deadline?",
    "Is the media lecture cancelled this week?", "What is normalization?", "When is my next exam?",
    "What did the TA say about lab test 3?", "Is there a bus service?", "When does the semester end?",
    "What are the attendance rules?", "Explain BCNF", "How many absences do I have in CSEN 502?",
    "What are the prerequisites for CSEN 605?", "Who teaches DMET 501?", "What is the remarking fee?",
    "Summarize the digital system design project", "What is my grade in MATH 501?",
    "Tell me a joke", "What is the capital of France?",
]

USER = "measure-user"


class FastDocs:
    """Real query embeddings; random document vectors (scan cost doesn't depend on content)."""

    def __init__(self, real):
        self.real = real
        self.rng = np.random.default_rng(1)

    def embed_documents(self, texts):
        return self.rng.standard_normal((len(texts), 384)).astype("float32").tolist()

    def embed_query(self, query):
        return self.real.embed_query(query)


def build(tmp: Path, real, full: bool):
    model = FastDocs(real)
    site_path = BASE_DIR / "site_index.db"
    service = GucSourcesService(model, database=GucSourcesDatabase(tmp / ("full.db" if full else "empty.db")),
                                site_index=SiteIndex(site_path if full else tmp / "none.db"))
    mail = MailService(real, database=MailDatabase(db_path=tmp / ("mail_full.db" if full else "mail_empty.db")))
    for batch in range(2):
        mail.ingest(USER, IngestBatch(emails=[
            IngestEmail(external_id=f"m{batch}-{i}", subject=f"CSEN 50{i % 3} update {i}", sender_name="Dr. X",
                        received_at="2026-11-10T10:00:00Z",
                        body_text=f"Quiz and lab test update number {i} for the course. " * 20)
            for i in range(15)
        ]))
    if full:
        service.save_portal(USER, [
            PortalItem(kind="notification", title=f"Notice {i}", item_date="2026-11-18", course_code="CSEN 502",
                       text=f"Quiz {i} theory of computation notice. " * 15)
            for i in range(60)
        ])
        paths = []
        for course_number in range(7):
            course = CmsCourseRef(course_id=course_number, season_id=70, code=f"CSEN 50{course_number}",
                                  name=f"Course {course_number}")
            for file_number in range(70):
                ref = CmsFileRef(path=f"/Uploads/70/{course_number}/{file_number}.pdf",
                                 title=f"Lecture {file_number}", type_label="Lecture slides", week="2026-11-7")
                service.save_cms_file(course, ref, "slide text " * 900)  # ~10 chunks
                paths.append(ref.path)
        service.link_files(USER, paths)
    return service, mail


def personal(service, mail, real, question):
    start = time.perf_counter()
    vector = real.embed_query(question)
    mail_context = mail.search(USER, question, query_vector=vector)
    hits, notes = service.search(USER, question, query_vector=vector)
    merged = merge_personal_evidence([mail_context.hits, hits], 3000, notes)
    return (time.perf_counter() - start) * 1000, len(merged.context_text)


def main():
    real = EmbeddingModel()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        results = {}
        for label, full in (("empty", False), ("full", True)):
            service, mail = build(tmp, real, full)
            personal(service, mail, real, "warm up")  # load caches
            times, chars = [], []
            for _ in range(3):
                for question in QUESTIONS:
                    elapsed, size = personal(service, mail, real, question)
                    times.append(elapsed)
                    chars.append(size)
            results[label] = (times, chars)
            rows = len(service._load_user(USER)[0]) + len(service._load_site()[0])
            print(f"{label:5}: {rows} GUC chunks | p50 {statistics.median(times):.1f} ms | "
                  f"p95 {np.percentile(times, 95):.1f} ms | median personal chars {statistics.median(chars):.0f}")
        added_p95 = np.percentile(results["full"][0], 95) - np.percentile(results["empty"][0], 95)
        print(f"added p95: {added_p95:.1f} ms (limit 100)")
        # Prompt size is measured end to end by scripts/measure_guc_prompt.py.


if __name__ == "__main__":
    main()
