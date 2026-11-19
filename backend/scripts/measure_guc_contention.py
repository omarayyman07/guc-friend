"""
Does a background "Connect GUC" slow down answers on the same machine?

Times the local part of answering (retrieval, reranking, evidence, prompt
building, verification; the model is a stand-in, so Groq's own time and
quota are excluded) for 5 questions while idle, then again while a
background thread embeds 100 CMS files exactly as a connect does.
Throwaway database. Run from backend/:  python scripts/measure_guc_contention.py
"""

import os
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["DATABASE_PATH"] = str(TMP / "measure.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.guc_sources.database import GucSourcesDatabase  # noqa: E402
from app.guc_sources.parsers import CmsCourseRef, CmsFileRef  # noqa: E402
from app.guc_sources.service import GucSourcesService  # noqa: E402
from app.main import chat_service, orchestrator  # noqa: E402
from scripts.measure_guc_prompt import CaptureLLM  # noqa: E402

QUESTIONS = ["What are the attendance rules?", "What is the remarking fee?", "What is normalization?",
             "When does the semester end?", "What are the prerequisites for CSEN 605?"]


def answer_times():
    times = []
    for question in QUESTIONS:
        chat = chat_service.create_chat("measure", user_id="contention-user")
        start = time.perf_counter()
        orchestrator.process_message(chat["id"], question, [], user_id="contention-user")
        times.append((time.perf_counter() - start) * 1000)
    return times


def background_connect(stop: threading.Event):
    service = GucSourcesService(orchestrator.retriever.embedding_model, database=GucSourcesDatabase(TMP / "guc.db"))
    course = CmsCourseRef(course_id=1, season_id=70, code="CSEN 501", name="Data Base I")
    for number in range(100):
        if stop.is_set():
            return
        ref = CmsFileRef(path=f"/Uploads/70/1/{number}.pdf", title=f"Lecture {number}",
                         type_label="Lecture slides", week="2026-11-7")
        service.save_cms_file(course, ref, f"Lecture {number} on relational databases and SQL. " * 120)


def main():
    orchestrator.llm = CaptureLLM()
    answer_times()  # warm up
    idle = answer_times()
    stop = threading.Event()
    worker = threading.Thread(target=background_connect, args=(stop,), daemon=True)
    worker.start()
    time.sleep(1)
    busy = answer_times()
    stop.set()
    worker.join(timeout=120)
    print(f"idle median {statistics.median(idle):.0f} ms | during connect median {statistics.median(busy):.0f} ms | "
          f"difference {statistics.median(busy) - statistics.median(idle):.0f} ms (limit 300)")


if __name__ == "__main__":
    main()
