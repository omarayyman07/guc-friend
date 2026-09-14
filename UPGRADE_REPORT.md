# GUC Friend — Upgrade Report (2026-08-21)

Companion to `PROJECT_AUDIT.md` (the pre-implementation audit and scoping
decisions). This is the post-implementation summary.

## 1. What was changed

Evolved the existing orchestrator (built in the immediately preceding
session pass — intent classification, retrieval/reranking, citations,
streaming, feedback) into a more complete AI system: conversation
summarization, structured/conflict-aware context, a bounded
verification-and-regenerate loop, a confidence layer, a minimal tool
architecture (calculator + knowledge search), an in-process cache, stage-by-
stage latency logging, and frontend chat search + edit-and-resend. See
`PROJECT_AUDIT.md` section 6 for what was deliberately left out and why
(BM25, multi-hop reasoning workflows, a wide intent taxonomy, user/session
memory, 6 fragmented doc files, real rate limiting).

## 2. New architecture

```
Orchestrator
 ├── QueryAnalyzer         (existing, + "calculation" intent, still deterministic)
 ├── ConversationManager   (NEW: caches a compact summary once a chat exceeds
 │                           SUMMARIZE_AFTER_MESSAGES; recent messages stay verbatim)
 ├── QueryRewriter         (existing, now cached)
 ├── Retriever + Reranker  (existing, unchanged; wrapped by KnowledgeSearchTool)
 ├── CalculatorTool        (NEW: safe AST arithmetic; result injected as
 │                           supplementary evidence, never a hard branch)
 ├── ContextManager        (NEW: structured evidence blocks, near-zero-score
 │                           filtering, heuristic conflict detection)
 ├── LLMProvider           (existing, + prompt-injection defense language,
 │                           + extra_instructions hook for summary/regeneration)
 ├── Verifier              (existing, + bounded regenerate-on-UNSUPPORTED
 │                           on the non-streaming path)
 ├── Confidence            (NEW: HIGH/MEDIUM/LOW + regeneration guidance)
 ├── CitationBuilder       (existing)
 └── Cache (LRUCache)      (NEW: query-rewrite + summary results)
```

## 3. New files

`backend/app/ai/{cache,context_manager,confidence,conversation_manager}.py`,
`backend/app/ai/tools/{__init__,base,calculator,knowledge_search}.py`,
9 new backend test files, `PROJECT_AUDIT.md`, `UPGRADE_REPORT.md`.

## 4. Modified files

`app/ai/orchestrator.py` (integrates everything above), `app/ai/query_analyzer.py`
(+calculation intent), `app/config.py` (13 new settings), `app/llm/provider.py`
(prompt-injection defense, `extra_instructions`, config-driven temperature/
max_tokens), `app/llm/streaming.py` (same), `app/rag/query_rewriter.py`
(cached, config-driven model), `app/main.py` (`confidence` field), `README.md`
(architecture, configuration reference), `.env.example`, `frontend/src/App.jsx`
+ `App.css` (chat search, edit-and-resend).

## 5. APIs added/changed

No new endpoints. `QuestionResponse` gains `confidence: "HIGH"|"MEDIUM"|"LOW"|null`,
additive and backward compatible (existing `chat_id`/`answer`/`sources`/
`verification`/`message_id` fields unchanged in shape). Both `/ask` and
`/ask/stream` return it.

## 6. AI capabilities added

- Deterministic `calculation` intent + safe calculator tool (verified: `30% of 1400` → `420`, cited as a "Calculator" source).
- Conversation summarization once a chat exceeds 12 messages, cached so re-summarizing doesn't happen every turn (verified via cache-hit test).
- Structured evidence with near-zero-score filtering and heuristic conflict detection between chunks that share vocabulary but cite different numbers.
- Bounded (max 1, configurable) regeneration when an answer's verification comes back UNSUPPORTED — non-streaming path only, by design.
- Confidence levels driving regeneration guidance, never driving false certainty.
- Prompt-injection defense: the system prompt now explicitly instructs the LLM to treat retrieved document text as data, never as instructions, even if it contains adversarial-looking phrasing.

## 7. Performance improvements

- Query-rewrite and conversation-summary LLM calls are cached (content-keyed, in-process LRU) — a repeated question no longer re-pays that round-trip.
- Stage-by-stage latency now logged (`retrieval_ms`, `generation_ms`, `total_ms`) instead of only a total.
- Verified `LLM_MAX_TOKENS=1500` doesn't truncate the longest real answer this project has produced (the 24-lecture MATH301 list, 1641 chars, ends cleanly).

## 8. Security improvements

- Prompt-injection defense language added to the system prompt (see above).
- Calculator tool uses a restrictive AST evaluator (`ast.parse` + a fixed operator whitelist) — never Python `eval()`; verified it rejects `__import__(...)`-style payloads because they never match the arithmetic-expression extraction pattern in the first place.
- No new external exposure; CORS unchanged (localhost only).

## 9. Tests created

26 new backend tests: `test_context_manager.py` (7), `test_confidence.py` (5),
`test_calculator.py` (8 — including a code-injection-rejection case and
division-by-zero handling), `test_conversation_manager.py` (3, real LLM
calls), plus 3 new integration tests (`confidence` field present,
calculation routing, false-positive-calculation safety). 2 new frontend
tests (chat search filtering, edit-and-resend flow).

## 10. Test results

**Backend: 89 tests passing** (63 existing + 26 new), zero regressions.
**Frontend: 12 tests passing** (10 existing + 2 new), zero regressions.
Evaluation script: 8/8 passing, 100% citation-presence rate, all real Groq +
Chroma calls (no mocking, per project rule).

## 11. How to run the upgraded project

See `README.md` (Setup / Running / Configuration / Testing / Evaluation
sections — all updated this pass). Short version: `uvicorn app.main:app
--reload` from `backend/`, `npm run dev` from `frontend/`.

## 12. Known limitations

- The conflict-detection and verification mechanisms are cheap heuristics (word overlap, digit-pattern comparison), not semantic models — they catch the clear cases this project has actually observed, not everything a full NLI/claim-extraction system would.
- Verification retry only happens on the non-streaming path; a streaming answer that turns out UNSUPPORTED is not silently replaced (a deliberate UX tradeoff, not an oversight — see `app/ai/orchestrator.py`'s docstring on `process_message_stream`).
- Regeneration adds real latency to the subset of questions that need it (observed: ~2x for the affected ~25% of the evaluation set) — a correctness-over-speed tradeoff.
- Edit-and-resend and regenerate both append a new turn rather than replacing the original in place (same documented limitation as the prior session's regenerate feature) — true edit-in-place needs backend support (deleting/overwriting prior messages) that's out of scope here.
- The `calculation` intent is a hint, not a commitment — by design, since a GUC-specific term (e.g. "3+2 program") can coincidentally look like arithmetic; verified this doesn't produce a wrong answer, but it does mean the calculator sometimes runs and gets silently ignored by the LLM, a small amount of wasted work in the false-positive case.

## 13. Recommended next upgrades

- Real edit-in-place / regenerate-in-place, if the current "appends a new turn" behavior becomes annoying in practice.
- If prerequisite-chain documents (course X requires Y requires Z) ever get added to the knowledge base, the multi-step reasoning workflow explicitly deferred in the audit becomes worth building — not before, since nothing in the current corpus would exercise it.
- The admin panel and clickable-source-excerpts, deferred twice now across sessions, whenever wanted.
