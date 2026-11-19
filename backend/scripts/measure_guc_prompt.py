"""
Prompt size with and without GUC sources, through the real answer
pipeline (real retrieval, real prompt building, stand-in model, no Groq).

For 20 fixed questions it records the size of the messages that would be
sent to Groq, for a student with no GUC data vs one with a full store.
Uses a throwaway database, never guc_friend.db. Run from backend/:
    python scripts/measure_guc_prompt.py
"""

import os
import statistics
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["DATABASE_PATH"] = str(TMP / "measure.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.guc_sources.database import GucSourcesDatabase  # noqa: E402
from app.guc_sources.parsers import CmsCourseRef, CmsFileRef, PortalItem  # noqa: E402
from app.guc_sources.service import GucSourcesService  # noqa: E402
from app.guc_sources.site_index import SiteIndex  # noqa: E402
from app.config import BASE_DIR  # noqa: E402
from app.llm.provider import build_messages  # noqa: E402
from app.main import chat_service, orchestrator  # noqa: E402
from scripts.measure_guc_overhead import QUESTIONS  # noqa: E402

USER = "measure-prompt-user"
FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "guc"


class CaptureLLM:
    client = None

    def __init__(self):
        self.sizes = []

    def generate_answer(self, question, context, history=None, extra_instructions=None):
        messages = build_messages(question, context, history, extra_instructions)
        self.sizes.append(sum(len(m["content"]) for m in messages))
        return "ok"


def full_service():
    from app.guc_sources.parsers import parse_cms_course_page, parse_notifications, parse_schedule

    service = GucSourcesService(orchestrator.retriever.embedding_model, database=GucSourcesDatabase(TMP / "guc.db"),
                                site_index=SiteIndex(BASE_DIR / "site_index.db"))
    items = parse_notifications((FIXTURES / "portal_notifications.html").read_text(encoding="utf-8"))
    items += parse_schedule((FIXTURES / "portal_schedule.html").read_text(encoding="utf-8"))
    service.save_portal(USER, items)
    page = parse_cms_course_page((FIXTURES / "cms_course.html").read_text(encoding="utf-8"))
    course = CmsCourseRef(course_id=126, season_id=70, code="CSEN 501", name="Data Base I")
    service.save_cms_announcements(USER, [(course, page.announcement_text)])
    for file in page.files[:30]:
        service.save_cms_file(course, file, f"{file.title}. Slides for {file.title} in Data Base I, week {file.week}.")
    service.link_files(USER, [f.path for f in page.files[:30]])
    service.mark_connected(USER, "done")
    return service


def run(label, service):
    llm = CaptureLLM()
    orchestrator.llm = llm
    orchestrator.guc_service = service
    orchestrator.tool_registry.get("guc_search").guc_service = service
    for question in QUESTIONS:
        chat = chat_service.create_chat("measure", user_id=USER)
        orchestrator.process_message(chat["id"], question, [], user_id=USER)
    print(f"{label:5}: median prompt chars {statistics.median(llm.sizes):.0f} | max {max(llm.sizes)} | n={len(llm.sizes)}")
    return llm.sizes


def main():
    empty = GucSourcesService(orchestrator.retriever.embedding_model, database=GucSourcesDatabase(TMP / "empty.db"),
                              site_index=SiteIndex(TMP / "none.db"))
    before = run("empty", empty)
    after = run("full", full_service())
    growth = statistics.median(after) / statistics.median(before) - 1
    print(f"median prompt growth: {growth:.1%} (limit 10%)")


if __name__ == "__main__":
    main()
