"""
Does a background "Connect GUC" slow down answers on the same machine?

Times the local part of answering (retrieval, reranking, evidence, prompt
building, verification; the model is a stand-in, so Groq's own time and
quota are excluded) for 5 questions while idle, then again while a
background thread does what a connect does for 100 CMS files: extract the
text of a 30-slide PowerPoint and a 30-page Word file, then embed it.
The process is pinned to ONE CPU core (the server has one vCPU).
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


def sample_files():
    from io import BytesIO

    import docx
    from pptx import Presentation
    from pptx.util import Inches

    deck = Presentation()
    for slide_number in range(30):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(4))
        box.text_frame.text = f"Slide {slide_number}: relational algebra, SQL joins and normalization. " * 6
    pptx_buffer = BytesIO()
    deck.save(pptx_buffer)
    document = docx.Document()
    for paragraph in range(30 * 8):
        document.add_paragraph(f"Paragraph {paragraph} about functional dependencies and BCNF decomposition. " * 3)
    docx_buffer = BytesIO()
    document.save(docx_buffer)
    return [(pptx_buffer.getvalue(), "lecture.pptx"), (docx_buffer.getvalue(), "notes.docx")]


def background_connect(stop: threading.Event):
    from app.guc_sources.extract import extract_text

    files = sample_files()
    service = GucSourcesService(orchestrator.retriever.embedding_model, database=GucSourcesDatabase(TMP / "guc.db"))
    course = CmsCourseRef(course_id=1, season_id=70, code="CSEN 501", name="Data Base I")
    for number in range(100):
        if stop.is_set():
            return
        data, name = files[number % 2]
        ref = CmsFileRef(path=f"/Uploads/70/1/{number}-{name}", title=f"Lecture {number}",
                         type_label="Lecture slides", week="2026-11-7")
        service.save_cms_file(course, ref, extract_text(data, name))


def pin_to_one_core():
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetProcessAffinityMask(kernel32.GetCurrentProcess(), 1)
    elif hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, {0})


def main():
    pin_to_one_core()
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
