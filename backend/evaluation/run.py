"""
Minimal evaluation smoke test -- NOT a metrics platform.

Runs a small set of real GUC questions through the real orchestrator
(real Chroma retrieval, real Groq generation -- no mocking, per project
rule) and checks whether the expected source document actually shows
up, or, for questions with no expected document, that the system
correctly refuses instead of making something up.

Usage (from backend/):
    python -m evaluation.run
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.main import app


QUESTIONS_PATH = Path(__file__).parent / "questions.json"


def run():

    client = TestClient(app)

    with QUESTIONS_PATH.open(encoding="utf-8") as f:
        cases = json.load(f)

    results = []
    created_chat_ids = []

    print(f"Running {len(cases)} evaluation questions...\n")

    for case in cases:

        question = case["question"]
        expected_document = case["expected_document"]

        start = time.monotonic()

        response = client.post(
            "/ask",
            json={"question": question, "history": []},
        )

        latency_ms = round((time.monotonic() - start) * 1000)

        if response.status_code != 200:
            results.append(
                {
                    "question": question,
                    "passed": False,
                    "detail": f"HTTP {response.status_code}",
                    "latency_ms": latency_ms,
                }
            )
            continue

        body = response.json()
        created_chat_ids.append(body["chat_id"])

        source_documents = {s["document"] for s in body["sources"]}

        if expected_document is None:
            passed = len(body["sources"]) == 0 or "couldn't find" in body["answer"].lower()
            detail = "correctly declined" if passed else "answered without expected refusal"
        else:
            passed = expected_document in source_documents
            detail = "found" if passed else f"missing (got: {sorted(source_documents)})"

        results.append(
            {
                "question": question,
                "passed": passed,
                "detail": detail,
                "latency_ms": latency_ms,
                "has_citation": len(body["sources"]) > 0,
                "verification": (body.get("verification") or {}).get("status"),
                "confidence": body.get("confidence"),
            }
        )

    # Clean up every chat this run created.
    for chat_id in created_chat_ids:
        client.delete(f"/chats/{chat_id}")

    print(f"{'PASS/FAIL':<10}{'LATENCY':>9}  QUESTION")
    print("-" * 70)

    passed_count = 0

    for result in results:

        status = "PASS" if result["passed"] else "FAIL"

        if result["passed"]:
            passed_count += 1

        print(
            f"{status:<10}{result['latency_ms']:>7}ms  "
            f"{result['question']}"
        )

        if not result["passed"]:
            print(f"           -> {result['detail']}")

    print("-" * 70)
    print(f"{passed_count}/{len(results)} passed")

    # A handful of derived metrics -- still a smoke test, not a
    # dashboard: enough to notice a regression in aggregate quality
    # even when every individual question still technically "passes".
    latencies = [r["latency_ms"] for r in results]
    citation_rate = sum(1 for r in results if r["has_citation"]) / len(results)
    unsupported_rate = sum(1 for r in results if r["verification"] == "UNSUPPORTED") / len(results)

    print()
    print(f"Average latency: {round(sum(latencies) / len(latencies))}ms")
    print(f"Max latency: {max(latencies)}ms")
    print(f"Citation presence rate: {citation_rate:.0%}")
    print(f"Unsupported-verification rate: {unsupported_rate:.0%}")

    return 0 if passed_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(run())
