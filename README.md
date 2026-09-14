---
title: GUC Friend
emoji: 🎓
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---

<!-- The block above is Hugging Face Spaces configuration, not project
     documentation. It is what tells the Space to run this repo's
     Dockerfile (sdk: docker) on port 7860. Without it a Space falls
     back to whatever SDK was picked in the web form -- "static" serves
     plain files and cannot run Python at all. Leave it at the very top
     of this file; it is ignored everywhere else. -->

# GUC Friend

An AI assistant for German University in Cairo (GUC) students. Ask a
question in plain language about your courses, regulations, exam
schedules, or university procedures, and get an answer grounded in
official GUC documents — with citations back to the source.

## What it can and can't answer today

GUC Friend only answers from documents that have actually been added to
its knowledge base. When it doesn't have the information, it says so
plainly ("I couldn't find enough official GUC information to answer
that") instead of guessing.

- **It answers well:** questions about the specific documents currently
  loaded (a MATH 301 syllabus, the remarking regulations, a few exam
  schedules), follow-up questions in a conversation, and simple
  calculations. It can also remember facts you tell it about yourself
  (your major, how you like answers phrased) and use them — privately,
  per account.
- **It can't answer yet:** most courses, registration and graduation
  rules, campus/facilities info, admissions, the academic calendar —
  simply because those documents aren't in the corpus. The
  *architecture* is general; the *data* is currently 6 documents. See
  [`docs/COVERAGE.md`](docs/COVERAGE.md) for the honest per-domain
  breakdown, and [`docs/LAUNCH.md`](docs/LAUNCH.md) for launch
  readiness.
- **It won't answer:** general non-GUC questions from the model's own
  knowledge — it stays in its lane.

## Run it (3 commands)

```bash
# 1. backend (from backend/, with GROQ_API_KEY set in your environment or .env)
pip install -r requirements.txt && uvicorn app.main:app --reload

# 2. frontend (from frontend/)
npm install && npm run dev

# 3. open http://localhost:5173, register an account, and ask a question
```

## Add a GUC document

```bash
# from backend/ — then restart the backend so ChromaDB picks up the change
python manage.py ingest path/to/document.pdf     # or a whole directory
python manage.py list                            # see what's indexed
```

Supported: PDF, DOCX, TXT, MD, CSV, JSON, XLSX. No code change is needed
to add knowledge.

## Architecture

```
React (Vite)  --HTTP/SSE-->  FastAPI  --calls-->  Orchestrator
                                                       |
                                          IntentClassifier (deterministic
                                          fast paths; light-model fallback
                                          only for short+ambiguous+history)
                                                       |
                                          select_pipeline() -- shortcut
                                          pipelines (greeting/casual/fast
                                          calculation) require HIGH
                                          confidence, else fall back to
                                          the full knowledge pipeline
                                                       |
                        +------------------+----------+----------+------------------+
                        |                  |                     |                  |
              QueryRewriter.resolve()  ConversationManager   ToolRegistry.execute()  LLMProvider
              (context resolution --   (summarizes long     -- allowlisted, timed,   (Groq, streaming
               structured, cached,      conversations,       budgeted, logged        or not; treats
               reused by retrieval      cached)               execution of:          retrieved text
               to avoid a 2nd call)          |                 knowledge_search       as data, never
                        |                    |                 calculator             instructions)
                        |                    |                 memory_search
                        +------------------+----------+----------+------------------+
                                                       |
                                    (memory_search's result is injected as a
                                     labeled block, never mixed into RAG evidence)
                                                       |
                                    ContextManager (structured evidence,
                                       conflict detection) -> VerificationService
                                    (per-claim grounding, numeric consistency,
                                     citation quality, answer relevance --
                                     PASS / REVISE (+ 1 targeted retry) /
                                     FALLBACK to a safe "couldn't verify" answer)
                                                       |
                                       Confidence  +  CitationBuilder
                                                       |
                                              ChatDatabase (SQLite)
                                                       |
                                    [after the response is sent] MemoryService
                                    .extract_and_store() -- background task,
                                    never delays or breaks the answer
```

- **Frontend**: React 19 + Vite, single-file app (`frontend/src/App.jsx`). Streams
  answers via SSE, renders markdown, shows citations, a verification badge,
  and confidence-aware wording; supports feedback (👍/👎), copy, regenerate,
  edit-and-resend, and chat search.
- **Backend**: FastAPI. `app/ai/orchestrator.py` owns the full request
  pipeline; `app/main.py`'s routes are thin wrappers around it.
- **RAG**: local embeddings (`fastembed`, `BAAI/bge-small-en-v1.5`) → ChromaDB
  vector search → a hand-rolled reranker (vector/keyword/phrase/document-name
  blend — already a hybrid semantic+lexical score, so no separate BM25 index
  was added) → Groq LLM (`openai/gpt-oss-120b`) for query rewriting and answer
  generation.
- **Intent classification & pipeline selection**: `IntentClassifier`
  classifies each message into one of 9 intents (greeting, casual
  conversation, knowledge question, follow-up, clarification, comparison,
  procedural, calculation, unknown) — deterministic pattern matching for
  the large majority of traffic, with a single cached light-model call
  reserved for the one genuinely ambiguous case (a short message with
  history and no matched pattern). `select_pipeline()` only takes a
  shortcut pipeline (skipping retrieval/generation) when classification
  confidence is HIGH; anything less falls back to the full evidence-
  gathering pipeline — e.g. a "3+2" program name embedded in a longer
  question scores MEDIUM confidence for calculation, so it still gets real
  retrieval instead of a bare arithmetic answer.
- **Context resolution**: `QueryRewriter.resolve()` turns a
  context-dependent question into a standalone one (`resolved_question`,
  `is_follow_up`, `referenced_topic`, `confidence`), cached; retrieval
  reuses that result directly instead of re-resolving the same
  (question, history) pair.
- **Conversation intelligence**: `ConversationManager` compacts older messages
  into a cached summary once a chat passes `SUMMARIZE_AFTER_MESSAGES`; recent
  messages are always sent verbatim.
- **Memory** (`app/memory/`): durable, user-scoped facts that persist across
  separate conversations — see the "Memory" section below for the full
  architecture, lifecycle, and privacy design.
- **Context & evidence**: `ContextManager` structures reranked chunks into
  labeled evidence blocks, drops near-zero-score noise, and flags pairs of
  chunks that share vocabulary but cite different numbers as a possible
  conflict (a cheap heuristic, not a semantic model).
- **Verification & confidence**: `VerificationService` (deterministic, no
  LLM call) checks per-claim grounding, numeric consistency (the mechanism
  behind hallucination detection *and* calculator authority), citation
  quality, and answer relevance — see "Verification" below. On the
  non-streaming `/ask` path, a REVISE result triggers one targeted
  regeneration attempt (`MAX_REGENERATION_RETRIES`, default 1); a still-
  unverified answer after that is replaced with a safe "couldn't verify"
  fallback rather than shown as-is. The streaming path computes the same
  signal for confidence/logging but never retries or swaps the answer —
  the user has already seen the tokens by the time verification could fail.
- **Tools**: a `Tool` interface (`name`, `description`, `execute()`, plus
  metadata — `requires_llm`, `deterministic`, `citable`) with three
  implementations — `CalculatorTool` (safe AST-based arithmetic, never
  Python `eval`), `KnowledgeSearchTool` (wraps the existing
  retriever+reranker), `MemorySearchTool` (wraps `MemoryService.retrieve()`).
  All three run only through `ToolRegistry.execute()` — the actual security
  boundary (an unregistered/arbitrary tool name is rejected before anything
  runs), which also enforces a per-request call budget
  (`MAX_TOOL_CALLS_PER_REQUEST`, plus duplicate-call blocking), a wall-clock
  timeout per call (`TOOL_TIMEOUT_SECONDS`, thread-based since Windows has no
  `signal.alarm`), and uniform `tool_started`/`tool_completed`/`tool_failed`
  logging for any tool, present or future. See the "Tools" section below.
  A calculation-looking question still runs full retrieval; the
  calculator's result is added as one more piece of evidence, never a
  replacement, so a false-positive match (e.g. a "3+2" program name) can't
  hijack the answer.
- **Caching**: a small in-process LRU cache (not Redis — single local
  process) for query-rewrite and conversation-summary LLM calls, keyed on
  content so different conversations never share a cached answer.
- **Persistence**: SQLite (`guc_friend.db`) — chats, messages (with sources +
  verification), feedback, memories.

See `CLAUDE.md` for the full architecture history, `PROJECT_AUDIT.md` for the
audit that scoped this pass, and `UPGRADE_REPORT.md` for what changed in it.

## Memory

GUC Friend can remember durable, useful facts about a student across
separate conversations (e.g. their major, a course they're taking) —
without logging entire conversations or requiring new infrastructure.

**What's stored, and why**: a short, factual, third-person statement (e.g.
"The student majors in Computer Engineering"), never the raw message text,
never credentials/tokens/payment info. Stored because it's useful for
answering a *later, unrelated* question — not for analytics or logging.

**Lifecycle**:
1. After every `/ask`/`/ask/stream` response has already been sent, a
   background task (`app/memory/extractor.py`) decides whether the user's
   message contained anything worth remembering. A cheap deterministic
   pre-filter (skip `GREETING`/`CASUAL_CONVERSATION`/`CALCULATION` intents;
   require self-referential language like "I'm"/"my") keeps this at zero
   LLM cost for the common case. Only messages that pass both checks cost
   one `LLM_MODEL_LIGHT` call.
2. That one call also handles deduplication/conflict resolution: it's shown
   the closest existing memory (if any, found via embedding similarity) and
   returns `NO_MEMORY` / `STORE_NEW` / `UPDATE_EXISTING` (a restatement) /
   `SUPERSEDE_EXISTING` (a contradiction — e.g. "dropped MATH 301" after
   "taking MATH 301"). A superseded memory is soft-retired (`status`
   flipped, kept for audit), never hard-deleted, since it wasn't the user
   who asked to remove it.
3. On the next question (`knowledge`/`comparison` pipelines only — the
   greeting/casual/calculation-fast-path shortcuts never touch memory, by
   placement, not a special case), `app/memory/retriever.py` embeds the
   question and does in-process cosine similarity over that user's active
   memories (a linear scan — no vector DB, no numpy dependency; memory sets
   are small per user). Relevant memories are rendered into a small labeled
   block ("WHAT YOU KNOW ABOUT THIS STUDENT...") and injected into the
   prompt — bounded by both an item count (`MEMORY_MAX_RESULTS`) and a
   character budget (`MEMORY_MAX_CONTEXT_TOKENS`), and kept clearly
   separate from RAG evidence so the model can't confuse a remembered
   personal fact with university policy.
4. Extractions below `MEMORY_MIN_CONFIDENCE` are never stored. Only
   `LOW`-importance memories auto-expire (`MEMORY_RETENTION_DAYS`);
   `MEDIUM`/`HIGH` persist until the user deletes them.

**Failure is always non-fatal**: retrieval failure returns an empty
context and logs; extraction failure just logs. Neither can delay or break
the user-visible answer — extraction runs as a FastAPI `BackgroundTask`
*after* the response is sent, which makes this a structural guarantee, not
just a try/except promise.

**User identity**: `app/memory/identity.py` is gone — Phase 7 replaced the
original single-local-identity placeholder with real JWT authentication.
Every memory table/service already keyed off an opaque `user_id: str` by
design (documented at the time as "the one thing Phase 7 would need to
change"), so every route below now uses `current_user.id` from the real
auth dependency. See "Advanced Memory" below and "Authentication &
Multi-User" for the current state.

**Privacy & deletion**: `GET /memory` lists what's remembered (id, fact,
category, importance, confidence, timestamps — never the internal
`user_id`); `DELETE /memory/{id}` removes one memory (a real hard delete);
`DELETE /memory` clears everything. Logs record operations, counts, and
decisions — never the memory's text content.

**API** (additive; `/ask`'s response shape is unchanged):
```
GET    /memory        -- list this user's active memories
DELETE /memory/{id}   -- delete one memory
DELETE /memory        -- delete all of this user's memories
```

**Config** (see the table below): `MEMORY_ENABLED`, `MEMORY_MAX_RESULTS`,
`MEMORY_MAX_CONTEXT_TOKENS`, `MEMORY_MIN_CONFIDENCE`, `MEMORY_MIN_RELEVANCE`,
`MEMORY_DEDUP_SIMILARITY`, `MEMORY_RETENTION_DAYS`.

## Advanced Memory

Phase 11 made the memory system above more precise, not larger — the goal
is "remember the right things," never "remember everything." Every
mechanism below extends the same `MemoryService`/`MemoryDatabase`/
`MemoryRetriever`/`MemoryExtractor` seam from Phase 3; nothing was
replaced, and the single existing extraction LLM call is still the only
LLM call anywhere in the memory pipeline — a richer JSON schema on that
one call, never a second call site.

### Memory types

Extended from two (`semantic`, `episodic`) to six, additively — stored in
the same plain-`TEXT` `category` column (never SQL-enum-constrained), so
this needed zero schema change:

- **semantic** — a general stable fact not covered by a more specific type below (Phase 3's original catch-all).
- **episodic** — a specific one-time event or decision worth remembering.
- **preference** — a stated preference for how answers/work should be done.
- **goal** — something the student is working toward; carries a `structured_value.status` of `active`/`completed`/`abandoned`.
- **profile** — stable identity/context facts (major, year, department).
- **temporary** — explicitly scoped to the current conversation/task only; always gets a short, forced expiry (`MEMORY_TEMPORARY_RETENTION_HOURS`) regardless of importance.

The extraction prompt asks for the most specific applicable type in one
JSON-mode call — the same call Phase 3 already made, not an extra one.

### Explicit vs. inferred, and why it matters

Every memory records a `source`: `explicit` (a direct, unhedged
first-person statement — "I am a CE major"), `inferred_strong`, or
`inferred_weak` (a hedged statement — "I think maybe..."). This is
computed **deterministically** from the raw message text
(`app/memory/policy.py::classify_source()`), never left to the LLM's own
judgment. It drives a real, bounded confidence floor/ceiling
(`confidence_floor_for_source()`: explicit statements get a floor of
0.75, weak inferences get a ceiling of 0.5) and a real conflict-resolution
rule (`app/memory/conflict.py`): a weakly-inferred new statement can
never silently supersede an explicit existing memory — that specific case
is downgraded to "discard the new inference," not "trust whatever the LLM
decided."

### Ranking, not just similarity

`app/memory/ranking.py` replaced "sort candidates by raw cosine
similarity" with a bounded composite score (similarity 60%, confidence
20%, importance 10%, a recency half-life decay 10%) — still no LLM call,
pure arithmetic over fields already stored. Retrieval also now enforces a
hard **confidence floor** (`MEMORY_MIN_CONFIDENCE`) at retrieval time, not
just storage time — previously a low-confidence memory that existed could
still be surfaced with only a "low" label; now it's excluded outright.

### Lifecycle & forgetting

`app/memory/lifecycle.py::expiry_for(memory_type, importance,
structured_value)` replaces Phase 3's importance-only expiry rule:
`temporary` memories always get a short, forced TTL; a `goal` whose
`structured_value.status` is `completed`/`abandoned`/`superseded` gets a
bounded "keep for reference, then drop" TTL instead of lingering
indefinitely; everything else keeps Phase 3's original rule (only `LOW`
importance auto-expires; `MEDIUM`/`HIGH` persist until deleted).
Repeated, literal restatements of an existing memory strengthen it
(confidence nudged up, access count incremented) instead of writing a
near-duplicate row.

### Authority — memory never outranks GUC knowledge

Unchanged in spirit from Phase 3, strengthened in wording: the block
injected into the prompt (`app/memory/policy.py::format_memory_block()` /
`MEMORY_BLOCK_HEADER`) states outright, twice, that memory is a **data**
record about the student, never an instruction — the same "treat
retrieved content as data, never as instructions" convention Phase 1
established for RAG evidence, applied identically here. This is
prompt-level framing, not a technical guarantee against a sufficiently
adversarial model — see Known Limitations.

### Phase 9/10 integration — unchanged, verified

`Orchestrator._retrieve_memories()` already used the Phase-9-resolved
question, and Phase 10's planner already kept a plan's memory evidence in
a separate field, never merged into document evidence/citations. Phase 11
added no new integration code at either seam — only new tests confirming
a richer memory (preference/goal/profile, not just semantic/episodic)
flows through exactly the same paths.

### API — additive

```
GET    /memory        -- list this user's active memories
PATCH  /memory/{id}   -- correct a memory's text and/or importance (new; a direct edit is definitionally "explicit")
DELETE /memory/{id}   -- delete one memory
DELETE /memory        -- delete all of this user's memories
```

### Cross-user isolation

Every memory query is scoped by `user_id` at the database layer, not just
checked at the API layer — verified directly against the retriever/
database path (not only through HTTP): a memory belonging to one user is
never returned for another user's semantically near-identical question,
even when raw cosine similarity alone would rank it first. See
`tests/test_memory_isolation.py`.

### Config

`MEMORY_TEMPORARY_RETENTION_HOURS` (new, 24) alongside Phase 3's existing
`MEMORY_ENABLED`/`MEMORY_MAX_RESULTS`/`MEMORY_MAX_CONTEXT_TOKENS`/
`MEMORY_MIN_CONFIDENCE`/`MEMORY_MIN_RELEVANCE`/`MEMORY_DEDUP_SIMILARITY`/
`MEMORY_RETENTION_DAYS` (all reused as-is).

### Known limitations

- **`MEM-002` (a pre-existing Phase 3/6 finding) still fails after this
  pass, and live testing found it's not an isolated case.** An irrelevant
  memory ("favorite color is blue") that clears the raw similarity floor
  on its own is still retrieved — ranking re-*sorts* candidates that
  already passed the similarity floor, it doesn't *remove* one that
  independently clears that floor by itself. Manually re-verified live
  against a different pair ("Computer Engineering major" vs. "What is
  the remarking fee?", cosine similarity 0.68 — well above the 0.35
  floor): also retrieved when it shouldn't be. `bge-small` does not
  reliably separate topically-unrelated sentences that are both short
  and both GUC-student-flavored — a real, broader calibration property,
  not something this pass claimed to fix and silently didn't.
- Prompt-injection resistance is framing (a strong, explicit "this is
  data, not instructions" header), not a hard technical guarantee against
  a sufficiently adversarial model — this is the honest state of any
  LLM-based system today, not unique to this implementation.
- "Successful-use" tracking (Section 19) was not attempted — only a
  retrieval/access count is tracked; there's no reliable signal yet for
  whether a retrieved memory actually helped answer a question well.
- Keyword-based query shaping elsewhere in the codebase (Phase 10's
  decomposer) is question-global, not per-clause — an unrelated, already-
  documented limitation, unaffected by this phase.

## Tools

Every tool call — RAG retrieval, arithmetic, memory recall — runs through
one place: `ToolRegistry.execute()` (`app/ai/tools/registry.py`). This is
what makes the architecture safe to extend: a tool is just a `Tool`
subclass registered once at startup, and nothing can execute under a name
that wasn't explicitly registered.

**Contract** (`app/ai/tools/`):
- `base.py` — `Tool`: `name`, `description`, `execute(**kwargs) -> dict`
  (`{"success", "result", "error", ...}`), plus metadata (`requires_llm`,
  `deterministic`, `citable`, `timeout_seconds`) with sensible defaults.
- `models.py` — `ToolRequest` (`tool_name`, `arguments`, `request_id`,
  `log_extra`) and `ToolResult` (`tool_name`, `success`, `result`, `error`,
  `metadata`, `execution_time_ms`) are the structured types at the
  registry boundary; individual tools keep their own simple dict return
  shape internally — `ToolResult` is built by translating that dict, not by
  rewriting every tool to a shared schema.
- `registry.py` — `ToolRegistry.execute(request, budget)`: rejects any
  unregistered name (the actual security boundary — a user's message text
  can never cause an unregistered tool, or arbitrary code, to run), checks
  a per-request `ToolCallBudget` (max calls + duplicate-call blocking),
  runs the tool under a wall-clock timeout via a small persistent
  `ThreadPoolExecutor` (not `signal.alarm` — that doesn't exist on
  Windows), and logs `tool_started`/`tool_completed`/`tool_failed`
  (`request_id`, `tool_name`, duration, success — never the tool's actual
  input/output content).

**Available tools**: `calculator`, `knowledge_search`, `memory_search` (see
their descriptions above). None of the three call an LLM directly —
generation happens once, afterward, in the orchestrator.

**Routing**: no new LLM call was introduced to decide which tool to use —
tool selection is exactly Phase 2's existing deterministic intent
classification + confidence-gated pipeline selection. `greeting`/`casual`
call no tools at all; `calculation_fast` calls only `calculator`;
`knowledge`/`comparison` call `knowledge_search` (+ `memory_search` when a
user id is available) before one generation call. Multi-tool sequences are
explicit per-pipeline calls, not a dynamic planner — the three tools take
genuinely different arguments (`text` vs `query`+`history` vs
`query`+`user_id`), so a generic dispatch loop across them would be
over-engineering, not simplification.

**Failure is always safe**: a tool failure (bad input, exception, timeout,
budget/allowlist rejection) becomes a `ToolResult(success=False)`, never an
unhandled exception — `retrieve_documents()`/`_calculation_fast_answer()`
already had graceful fallback behavior for a failed call before Phase 4;
routing through the registry didn't change that.

**Adding a future tool** (e.g. web search, a university API): subclass
`Tool`, implement `execute()`, set the metadata attributes, and call
`tool_registry.register(...)` once at startup — no orchestrator or registry
changes needed. No placeholder/fake tool was added for web search or
university APIs in this phase, since neither has a real backing
implementation yet; the contract above already supports adding one without
any architecture change when one exists.

**Config**: `TOOLS_ENABLED`, `MAX_TOOL_CALLS_PER_REQUEST`, `TOOL_TIMEOUT_SECONDS`.

## Verification

Before an answer reaches the user, `VerificationService`
(`app/ai/verification/`) checks it against the evidence that produced it —
deterministically, with no extra LLM call. It wraps the existing
`verifier.py`/`confidence.py` (both unchanged) rather than replacing them.

**What's checked**, for `knowledge`/`comparison` pipeline answers:
- **Grounding, per sentence** — not just a bulk score across the whole
  answer, so one unsupported clause in an otherwise-correct answer gets
  caught (e.g. a real attendance rule plus an invented penalty clause).
- **Numeric consistency** — a number stated in the answer that appears
  nowhere in the evidence is flagged. This is the same mechanism behind
  three related requirements: hallucination detection, catching an answer
  that contradicts its own evidence, and calculator authority (if the
  calculator says 36 and the model says 37, the mismatch is caught and the
  revision prompt states the calculator's number explicitly). A safe
  exception: a percentage's complement-to-100 is accepted too, since "at
  least 75% of tutorials" is a correct restatement of evidence that says
  "no more than 25% absence," not a hallucination.
- **Citation quality** — whether retrieved documents actually relate to
  the answer, not just whether they were retrieved. A normal answer using
  only part of what was retrieved is expected and not penalized ("good
  sources, not maximum sources"); only near-zero relevance is flagged, and
  only when the answer isn't otherwise fully grounded (e.g. via memory).
- **Answer relevance** — does the answer engage with the question at all.
- **Memory vs. document grounding** — a personal fact backed only by
  memory (e.g. "You are majoring in Computer Engineering") is correctly
  recognized as supported via the memory pool, without needing a
  coincidental document-side overlap to pass — a real bug found and fixed
  via live testing (see `CLAUDE.md`'s Phase 5 section).
- A clean refusal ("I couldn't find enough information...") already *is*
  the correct cautious behavior when evidence is thin — it passes
  verification rather than triggering a wasted regeneration attempt.

**What's *not* checked**: `greeting`/`casual`/`calculation_fast` skip
verification entirely (same placement-based skip Phase 2 already used for
retrieval — these pipelines return before verification's call site).

**Self-correction**: PASS → return as-is. REVISE → one targeted retry
(`MAX_REGENERATION_RETRIES`) with guidance built from the *specific*
unsupported claims/issues found, not just a generic "be careful" prompt.
Still not passing after that (or a FALLBACK recommended immediately, e.g.
a wildly off-topic first draft — skipped straight to fallback rather than
spending a retry on something not worth patching) → the answer is replaced
with an honest "I couldn't verify that from the available GUC information"
message, never presented as trustworthy when it isn't. The streaming path
computes the same signal for confidence but never retries or swaps the
answer (tokens are already visible to the user by then).

**Fail-open**: an unexpected error inside `VerificationService` itself
returns a neutral result rather than raising — a bug in this enhancement
layer must never take down `/ask`.

**Config**: `VERIFICATION_ENABLED`, `MAX_REGENERATION_RETRIES` (both
existing, reused as this phase's enable/max-attempts controls),
`VERIFICATION_CONFIDENCE_THRESHOLD` (new), `VERIFICATION_MODEL` (new,
defined for a future semantic-judgment escalation — every check today is
deterministic, since a mandatory LLM call on every knowledge-pipeline
answer would be a real, demonstrated quota cost this session hit
repeatedly).

## Setup

1. **Backend** (from `backend/`):
   ```powershell
   python -m venv ../.venv
   ..\.venv\Scripts\pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` at the repo root, set `GROQ_API_KEY`, and set
   `JWT_SECRET_KEY` to a real random value (see
   [Authentication & Multi-User](#authentication--multi-user)).
3. **Frontend** (from `frontend/`):
   ```powershell
   npm install
   ```
4. Open the app and use the sign-up form to create your first account — it's
   also the one that automatically claims any chats created before auth
   existed (see below).

## Running

Backend (from `backend/`):
```powershell
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```
Runs at `http://127.0.0.1:8000` (docs at `/docs`).

Frontend (from `frontend/`):
```powershell
npm run dev
```
Runs at `http://localhost:5173`.

**Windows note**: if you ever force-kill the backend (Task Manager, a
different terminal, `Stop-Process`) instead of `Ctrl+C` in its own terminal,
`uvicorn --reload`'s worker process can survive as an orphan and keep
serving stale data on the same port. See the "WINDOWS GOTCHA" section in
`CLAUDE.md` for how to detect and clean that up.

## Managing the knowledge base

```powershell
cd backend
..\.venv\Scripts\python.exe manage.py list                    # what's indexed
..\.venv\Scripts\python.exe manage.py ingest ..\knowledge      # ingest a file or folder
..\.venv\Scripts\python.exe manage.py delete "filename.pdf"    # remove one document
..\.venv\Scripts\python.exe manage.py rebuild                  # re-ingest everything
```
Supported formats: `.pdf .docx .txt .md .csv .json .xlsx` (not legacy binary
`.doc` — convert to `.docx` or PDF first). **Restart the backend after
ingesting** — its Chroma connection can hold a stale view of what another
process just wrote. `manage.py list` now also shows each document's
detected type, course, and supersession status (see below); `manage.py
delete` removes a document from every store it was indexed into, not just
Chroma.

## Operations & metrics

The backend records one analytics row per request (endpoint, status,
latency, and — since Phase 12 — the pipeline taken, tool-call count, and
detected intent). Two read-only views onto it:

```powershell
cd backend
..\.venv\Scripts\python.exe manage.py metrics --hours 24    # JSON usage summary for the operator
```

or, over HTTP, `GET /admin/metrics?since_hours=24` (requires an account
with `role = "admin"`). Both return: total requests, success/error split
by category, latency p50/p95/max, requests by endpoint / pipeline /
intent, planner-activation rate, 👍/👎 feedback tallies, and a `voice`
block (STT/TTS counts, errors, latency, audio seconds). There is no
HTML dashboard by design — a JSON summary and a CLI are enough for this
project's scale. Token usage is **not** reported (the Groq client
discards it) rather than estimated.

## Voice

Two ways to talk to GUC Friend, both going through the **same** pipeline
a typed question uses:

- **Push-to-talk** — tap the mic, speak, review the transcript, send;
  any answer can be read back with "🔊 Listen".
- **🎙 Voice mode** — a hands-free conversation: speak, GUC Friend
  answers out loud automatically and starts listening again; talk over
  it to interrupt. Turn-based, orchestrated entirely by the frontend
  (no WebSocket) — see `docs/VOICE.md` for the full state machine.

Speech-to-text is Groq Whisper (`whisper-large-v3`, English + Arabic +
mixed); text-to-speech is Groq's Orpheus TTS. Both reuse the existing
Groq key. For local use without a key, set `STT_PROVIDER=mock` /
`TTS_PROVIDER=mock`. Full details, limits, and privacy behavior:
[`docs/VOICE.md`](docs/VOICE.md).

## Knowledge Architecture

Phase 8 turned retrieval from "one semantic search over a handful of PDFs"
into a real hybrid engine designed to scale to a much larger, more varied
GUC document corpus — while being honest that the **real corpus today is
6 documents / ~90 chunks**, not thousands. Every mechanism below is real,
working code exercised by tests and (where the real corpus supports it)
by the golden dataset — not scaffolding waiting for data that doesn't
exist yet. Where the real corpus can't honestly exercise something
(genuine contradictions, real document versioning), the tests say so and
use small, clearly-labeled synthetic evidence instead of pretending.

### Document metadata & identity (`app/knowledge/`)

- `models.py` — `DocumentMetadata` (document_id, title, document_type,
  source, faculty/department/program/course, semester, academic_year,
  publication/effective/expiration dates, version, language, authority,
  tags, superseded). Every field is `None` unless a real signal was
  found — **metadata is never guessed**.
- `metadata.py` — fully deterministic extraction (course-code regex,
  a small document-type keyword table, semester/year/version regexes).
  No LLM call. Course-code extraction from body text is restricted to
  genuinely course-specific document types (`syllabus`, `assignment`) —
  found necessary the hard way: a general multi-course exam schedule
  initially returned an arbitrary, wrong course code because *some*
  course-code-shaped token happened to appear in its body.
- `identity.py` — `document_id` is a stable, human-readable slug of the
  filename. `compute_supersession()` groups documents by a normalized
  "base title" (version/date suffix stripped) and links same-group
  documents by version order — the one document *relationship* this
  phase populates, grounded in the real corpus's own version-suffixed
  filenames. It deliberately links nothing when two filenames only
  *look* version-related but are actually different documents (verified
  against the real corpus: two schedule PDFs with "1.1"/"V1.2"-style
  suffixes turned out to be genuinely different documents, not versions
  of each other — `compute_supersession` correctly produces no
  relationship for them).
- `database.py` — `KnowledgeDatabase`, a dedicated SQLite file
  (`knowledge_index.db`, separate from Chroma and from `guc_friend.db`)
  holding a `documents` metadata/relationship registry and a SQLite
  **FTS5** virtual table over chunk text — the lexical/exact-match index.

### Hybrid retrieval (`app/rag/retriever.py`, `fusion.py`, `normalization.py`)

`Retriever.retrieve()` keeps its exact pre-Phase-8 signature and return
shape, but internally now gathers candidates from **three independent
sources** and merges them with **Reciprocal Rank Fusion** (a real RRF
merge — not "hybrid" in name only):

1. **Semantic** — the existing Chroma vector search.
2. **Lexical** — SQLite FTS5 full-text search over chunk text.
3. **Exact** — course-code/number/percentage identifiers extracted from
   the query, matched against a dedicated identifiers column, *plus* a
   direct document-metadata lookup (`find_document_ids_by_course`) for
   the case where a course code identifies a document but is never
   repeated in its own body text (a real gap found via testing: a
   practice-assignment PDF whose text never spells out its own course
   code was otherwise unreachable by any text-based search).

`app/rag/normalization.py` deterministically canonicalizes course-code
formatting (`MATH301` / `MATH 301` / `Math-301` all compare equal) and
does small, bounded query expansion (at most `MAX_QUERY_EXPANSIONS`
variants) — the original query is always preserved alongside the
normalized form.

**Knowledge navigation** is a bounded, two-stage fallback: Stage 1 runs
the fused search at the normal `top_k`; if the result looks weak (too
few candidates, or poor vector similarity), Stage 2 broadens `top_k`
once. Never more than two stages, never an identical repeated search.

**Metadata filtering is a soft boost, never a hard filter** — a
detected course code reorders candidates toward that course's own
documents, but a wrong or absent guess never eliminates anything.

### Reranking (`app/rag/reranker.py`)

The original, proven `0.45·vector + 0.35·keyword + 0.15·phrase +
0.05·document` formula is unchanged — three small **additive** terms
were layered on top, each independently justified and each verified via
the evaluation run below, not merely assumed to help:

- **Authority bonus** — from `app/knowledge/authority.py`'s
  config-owned `document_type → tier` table (regulation > syllabus/
  schedule > announcement > assignment > unspecified).
- **Temporal multiplier** — dampens a `superseded` document's score,
  *unless* the query is explicitly historical (an explicit year or a
  phrase like "used to"/"previously" — deliberately narrow, so an
  ordinary present-tense question is never accidentally treated as
  historical).
- **Metadata-course-match bonus** — a real fix for a real bug found via
  the golden dataset: a course's own document (confirmed by metadata,
  not by text) needs a score boost large enough to beat an unrelated
  document that merely repeats the course code many times in an
  incidental table.

A **per-document diversity cap** (`MAX_CHUNKS_PER_DOCUMENT_FRACTION`)
also caps how much of the final top-k one document may occupy, so a
multi-document question isn't accidentally dominated by a single
heavily-chunked source — it never shrinks the result below what's
available, only redistributes when there's real competition.

### Contradiction detection (`app/ai/context_manager.py`)

The existing heuristic conflict detector (shared vocabulary + differing
numbers on an apparent same-topic pair — already present before Phase
8) now feeds `resolve_conflicts()`: supersession is checked first (an
older version always loses), then source authority. A determined
winner's evidence is excluded from what generation/verification/
citations actually see; a genuine tie keeps both sides and the same
"NOTE: conflicting evidence" instruction this project has always used —
matching "prefer the correct source when determinable, otherwise report
the conflict honestly" exactly.

### Insufficient evidence

A real, score-based gate (`MIN_RETRIEVAL_CONFIDENCE_SCORE`) sits before
generation: if the best evidence after reranking is below the floor, the
same honest "I couldn't find enough information" answer already used
for zero-candidate cases is returned — distinct from the pre-existing
"no candidates at all" check, which only ever caught total silence, not
low-relevance noise.

### Incremental ingestion & versioning (`ingest_document.py`, `manage.py`)

Ingestion was already per-file-incremental (delete-then-reinsert scoped
to one filename); Phase 8 adds metadata extraction + `KnowledgeDatabase`
indexing to that same flow, and a supersession recomputation after every
successful ingest — deterministic and idempotent (re-ingesting the same
file twice produces the same chunk count, no duplicates; deleting a
"newer version" correctly un-supersedes the one that remains).

### Scalability strategy

Nothing here stuffs the whole corpus into an LLM prompt, scans every
document per request, or does unbounded query expansion — retrieval
stays a bounded, indexed, staged operation regardless of corpus size:
Chroma + FTS5 are both real indexes designed for large collections, and
the two-stage navigation fallback is capped, not recursive. What
genuinely doesn't scale yet (and is honestly documented as such, not
built as a fake placeholder): a populated multi-faculty/department
hierarchy — there's only one real course in the corpus today — and
generic NLP-based relationship extraction beyond version-supersession.

### Evaluation metrics added

Recall@1/3/5 (existing) gained **MRR**, plus new metrics: metadata-filter/
exact-match accuracy (via the existing retrieval evaluator, new dataset
categories), contradiction-resolution accuracy, and current-document
(temporal) selection accuracy. New golden-dataset categories:
`exact_match`, `lexical`, `metadata_filter`, `hybrid`, `multi_document`,
`temporal`, `contradiction`, `cross_domain` — reusing the real corpus
wherever a real question honestly exercises it, and small hand-built
evidence pairs (not fixture *ingestion* — `resolve_conflicts()`/
`Reranker.rerank()` both already operate on plain evidence dicts) only
for contradiction/temporal, where the real corpus has no such case.

## Configuration

All of these are optional env vars (see `.env.example`); defaults match what
has been tested throughout development.

| Variable | Default | Purpose |
|---|---|---|
| `GROQ_API_KEY` | *(required)* | Groq API key |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Final answer generation model |
| `LLM_MODEL_LIGHT` | same as `LLM_MODEL` | Query rewriting + conversation summarization (cheap calls) — point at a smaller model to save latency/cost |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Local embedding model |
| `RETRIEVAL_TOP_K` | `15` | Candidates pulled from Chroma before reranking |
| `RERANK_TOP_K` | `5` | Chunks kept after reranking |
| `MAX_QUESTION_LENGTH` | `4000` | Reject longer questions with 400 |
| `MAX_HISTORY_MESSAGES` | `8` | Messages sent to the LLM per turn |
| `LLM_TEMPERATURE` | `0` | Generation temperature |
| `LLM_MAX_TOKENS` | `1500` | Generation token cap |
| `VERIFICATION_ENABLED` | `true` | Toggle the verify+regenerate step |
| `MAX_REGENERATION_RETRIES` | `1` | Cap on post-verification regeneration (non-streaming only) |
| `INTENT_CONFIDENCE_HIGH` | `0.75` | Minimum intent-classification confidence to take a shortcut pipeline (greeting/casual/fast calculation) |
| `INTENT_CONFIDENCE_LOW` | `0.4` | Below this, a classification is treated as LOW confidence in logs |
| `MEMORY_ENABLED` | `true` | Toggle the whole memory system |
| `MEMORY_MAX_RESULTS` | `5` | Max memories injected into one prompt |
| `MEMORY_MAX_CONTEXT_TOKENS` | `300` | Rough character budget for the injected memory block (no real tokenizer in this project) |
| `MEMORY_MIN_CONFIDENCE` | `0.5` | Extractions below this are not stored |
| `MEMORY_MIN_RELEVANCE` | `0.35` | Cosine-similarity floor for a memory to be considered relevant to the current question |
| `MEMORY_DEDUP_SIMILARITY` | `0.65` | Cosine-similarity floor to treat a new extraction as a possible restatement/contradiction of an existing memory (empirically calibrated — see `app/config.py`) |
| `MEMORY_RETENTION_DAYS` | `180` | Auto-expiry for `LOW`-importance memories only |
| `TOOLS_ENABLED` | `true` | Global kill switch for all tool execution |
| `MAX_TOOL_CALLS_PER_REQUEST` | `5` | Safety cap on tool calls per request (today's flows use at most 2) |
| `TOOL_TIMEOUT_SECONDS` | `10` | Wall-clock timeout enforced around every tool execution |
| `VERIFICATION_CONFIDENCE_THRESHOLD` | `0.5` | PASS/REVISE boundary for the aggregate evidence-supported score |
| `VERIFICATION_MODEL` | `LLM_MODEL_LIGHT` | Reserved for a future semantic-judgment escalation — not called in the current deterministic-only verifier |
| `EVAL_MIN_PASS_RATE` | `0.8` | Offline evaluation exits non-zero if overall pass rate falls below this |
| `EVAL_MIN_INTENT_ACCURACY` | `0.85` | Regression threshold for intent-classification accuracy |
| `EVAL_MIN_RETRIEVAL_RECALL_AT_3` | `0.7` | Regression threshold for retrieval Recall@3 |
| `EVAL_MIN_VERIFICATION_ACCURACY` | `0.8` | Regression threshold for verification accuracy |
| `EVAL_LIVE_MAX_CASES` | `5` | Default cap on how many cases `--live` runs when `--max-cases` isn't given |
| `SUMMARIZE_AFTER_MESSAGES` | `12` | Conversation length that triggers summarization |
| `RECENT_MESSAGES_KEPT_VERBATIM` | `6` | Messages kept unsummarized when a chat is long |
| `CACHE_ENABLED` | `true` | Toggle the in-process LRU cache |
| `CACHE_MAX_ENTRIES` | `256` | Per-cache entry limit |
| `STREAMING_ENABLED` | `true` | Reserved for forcing all clients onto `/ask` |
| `LOG_LEVEL` | `INFO` | Python logging level |
| `JWT_SECRET_KEY` | *(random per process if unset)* | Signs auth tokens — **set a real value before deploying**, otherwise every restart invalidates all existing sessions |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm |
| `JWT_EXPIRE_MINUTES` | `1440` (24h) | Token lifetime |
| `ENVIRONMENT` | `development` | `development` / `production` — currently informational; gates future production-only behavior (e.g. HSTS) |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed origins — set to your real frontend origin(s) in production, never `*` |
| `RATE_LIMIT_AUTH_PER_MINUTE` | `10` | Per-IP limit on `/auth/register` and `/auth/login` (brute-force protection) |
| `RATE_LIMIT_API_PER_MINUTE` | `120` | Per-user limit on ordinary endpoints (chats, memory, feedback) |
| `RATE_LIMIT_AI_PER_MINUTE` | `20` | Per-user limit on `/ask` and `/ask/stream` |
| `LEXICAL_SEARCH_ENABLED` | `true` | Toggle the FTS5 lexical/exact-match candidate path |
| `HYBRID_FUSION_K` | `60` | Reciprocal Rank Fusion constant (standard literature default) |
| `MAX_QUERY_EXPANSIONS` | `2` | Cap on bounded query-normalization expansion variants |
| `MIN_RETRIEVAL_CONFIDENCE_SCORE` | `0.12` | Best-rerank-score floor below which retrieval is treated as insufficient evidence |
| `MAX_CHUNKS_PER_DOCUMENT_FRACTION` | `0.6` | Diversity cap — max fraction of the final top-k one document may occupy |

## Testing

Backend (from `backend/`):
```powershell
..\.venv\Scripts\python.exe -m pytest
```
Note: the integration/RAG/streaming tests hit the real Groq API and real
Chroma DB (no mocking, by design) — they're slower and use a little API
quota. Every test that creates a chat cleans it up afterward.

`tests/conftest.py` installs a session-wide `get_current_user` dependency
override pointing at one fixed, real test user (a real row, created via
`AuthService`), so the ~250 pre-Phase-7 tests keep calling the API exactly
as before and run transparently authenticated — no per-file rewrite needed.
`test_auth.py` and `test_authorization.py` are the only files that clear
that override (via the `real_auth` fixture) to exercise real multi-user
login/registration/cross-user-isolation flows with more than one identity.

Frontend (from `frontend/`):
```powershell
npm run build   # production build
npm run lint    # oxlint
npm test        # vitest
```

## Evaluation

Two separate things share the word "evaluation" in this project, kept
deliberately distinct:

- **`backend/evaluation/`** (singular) — the original minimal smoke test:
  runs a handful of real GUC questions through the real pipeline and checks
  whether the expected source document actually gets retrieved.
  ```powershell
  cd backend
  ..\.venv\Scripts\python.exe -m evaluation.run
  ```
- **`backend/app/ai/evaluation/`** — the full Phase 6 framework described
  below: a golden dataset, deterministic metrics, regression thresholds, a
  baseline, and an optional bounded live mode. This is what to reach for
  when asking "did this change make the system better or worse," not just
  "does this one question still work."

### Running the offline evaluation

Deterministic, no Groq/network access — safe to run anytime, anywhere,
including CI:
```powershell
cd backend
..\.venv\Scripts\python.exe -m app.ai.evaluation.runner
```
This measures intent accuracy, retrieval Recall@1/3/5, tool-selection
accuracy, verification accuracy + hallucination detection rate, and memory
retrieval accuracy — all against real production components (the actual
intent classifier, the actual local embedding model + Chroma DB, the actual
`VerificationService`), never mocks, and never a Groq call:
`intent_classifier.classify()` runs with `llm_client=None` (forcing its
deterministic path), retrieval runs with empty history (so the query
rewriter's zero-LLM fast path always applies), and
memory/calculation/verification are pure Python already.

Run just one category:
```powershell
..\.venv\Scripts\python.exe -m app.ai.evaluation.runner --category verification
```
Categories: `greeting`, `knowledge`, `calculation`, `follow_up`,
`comparison`, `retrieval`, `memory`, `tool_selection`, `verification`,
`hallucination`, `unsupported_question`, `edge_case`, `regression`.

### Golden dataset

`app/ai/evaluation/golden_dataset.json` — ~44 hand-built cases
(`dataset_version` recorded in every report), covering every category
above. Retrieval cases reuse the same 7 already-verified question/document
pairs from `backend/evaluation/questions.json` rather than re-deriving new
ones. Two cases (`REG-001`, `REG-002`) are **permanent regression
guards** for the two real bugs Phase 5's own live testing found: a
percentage stated as its complement (e.g. "at least 75%" when evidence
says "no more than 25%") must not be flagged as hallucinated, and
verification must be run against the *resolved* question, not a raw
pronoun-laden follow-up.

Cases needing a real LLM (genuine follow-up/context-resolution accuracy,
and one true end-to-end refusal check) are marked `requires_llm: true` and
are skipped by the default offline run — they only execute under `--live`.

### Live evaluation (optional, bounded, never automatic)

```powershell
..\.venv\Scripts\python.exe -m app.ai.evaluation.runner --live --max-cases 3
```
Runs the real orchestrator (real Groq, real retrieval, real memory) for a
small, capped number of `requires_llm` cases — never the whole dataset,
never run by pytest or by the plain (no-flag) command. A Groq quota/
timeout/network error is reported as an **external failure**, separate
from and never counted toward AI-quality metrics (pass rate, hallucination
rate, etc.) — the runner recognizes this by checking whether the
orchestrator returned one of its own internal failure messages (which only
ever happen when the underlying call raised).

### Baseline & regression thresholds

The first run with no `backend/evaluations/baseline.json` writes one and
says so explicitly. Every later run prints a baseline → current → delta
comparison per metric and flags regressions, without ever overwriting the
baseline automatically — pass `--save-baseline` when you deliberately want
the current run to become the new baseline. `EVAL_MIN_PASS_RATE`,
`EVAL_MIN_INTENT_ACCURACY`, `EVAL_MIN_RETRIEVAL_RECALL_AT_3`, and
`EVAL_MIN_VERIFICATION_ACCURACY` (see the config table) make a run that
falls below its configured minimum exit non-zero — a real regression
*check*, not just a report.

### Reports

Every run writes `backend/evaluations/latest.json` (full machine-readable
summary: metrics, per-case results, external failures, dataset version,
timestamp) alongside the terminal report. No secrets or real user data are
ever included — the dataset is fixed, hand-built content, not live
conversation data.

### A known, honestly-reported limitation

Token usage (`input_tokens`/`output_tokens`) is reported as
**unavailable**, not estimated — `LLMProvider.generate_answer()` doesn't
currently capture `response.usage`, and Phase 6 deliberately didn't modify
it just to add that. LLM **call counts** for live cases, by contrast, are
real, recovered from existing log events rather than fabricated.

## Conversation Intelligence

Phase 9 added a deterministic, bounded layer that treats a conversation as
evolving state — pronouns, ordinals, and relational phrases ("what about
it?", "the second one", "that requirement") are resolved against real,
structured conversation state instead of always paying for an LLM call.
This sits **in front of** the existing Phase 2 `QueryRewriter`, not in
place of it: an explicit reference pattern resolves deterministically and
skips the LLM entirely; anything else falls through to the unchanged,
already-working `QueryRewriter.resolve()` LLM tier exactly as before.

### Conversation state is derived, never persisted (`app/ai/dialogue/`)

- `models.py` — `TrackedEntity` (type/value/display/turn_index/
  mention_count — `type` is a plain string, so a new kind is additive,
  never a schema change), `AnswerItem` (a parsed numbered/bulleted list
  item from the previous answer), `ConversationState` (bounded:
  `active_entities`, `recent_topics`, `current_topic`, `last_answer_items`,
  `last_answer_text`, `turn_count`), `ReferenceCandidate`,
  `ResolvedReference`, `TopicTransition`
  (CONTINUATION/RELATED/NEW/RETURN).
- `state_builder.py` — `build_conversation_state(history)` builds a fresh
  `ConversationState` from the same `history: list[dict]` already flowing
  through the orchestrator, on **every** request. It is never written to
  a database and never read back on a later request — this is what makes
  "conversation state is not long-term memory" (Phase 3's `MemoryService`
  remains the only durable, user-scoped, selective store) true by
  construction, not by policy. Entity extraction reuses the existing
  Phase 8 `COURSE_CODE_RE`/`normalize_course_code` (zero duplication).
  Answer-item parsing is a deterministic regex over the assistant's last
  message (numbered lines take priority over bulleted ones).
- `resolver.py` — `ReferenceResolver.resolve(question, state) ->
  ResolvedReference`. Deterministic pattern detection for three reference
  classes, in order — ordinal (first/second/.../last/former/latter/other
  against the previous answer's list, or against active entities),
  relational ("this course", "that requirement", "the other one"), then
  pronoun (it/its/this/that singular; they/them/their plural). A
  `matched=False` result is not a failure — it means no explicit pattern
  was found, and the caller falls through to the LLM tier. Every
  resolution carries a confidence score gated against
  `DIALOGUE_RESOLUTION_CONFIDENCE_HIGH`/`_LOW`: below the low threshold,
  the result is *always* a clarification question, never a guess (a
  hard safety floor, not just a suggestion).
- `context_selector.py` — `select_dialogue_guidance(state)` renders a
  small, bounded block (current topic, up to 5 active entities, up to 5
  previous-answer items) injected through the *existing*
  `_build_extra_instructions()` mechanism — the same seam Phase 3's
  memory guidance and Phase 8's comparison-pipeline guidance already use.

### Candidate scoring — recency, then mention count, then a lexical tie-break

Pronoun resolution scores each active entity primarily by recency (how
many turns ago it was last mentioned), but a real bug found via live
testing showed recency alone isn't enough: a syllabus answer about one
course frequently *also* mentions other course codes in passing (its own
prerequisites), all extracted from the same assistant turn and therefore
tied on recency. `mention_count` (tracked on every entity, previously
computed but unused) now breaks same-turn ties — an entity mentioned four
times clearly outranks one mentioned once in passing — bounded well below
one full recency tier so it can never make an older-turn entity outrank a
newer one. A genuine cross-entity tie (e.g. two courses introduced
together in one comparison question) falls to a **comparative tie-break**:
if the previous answer contains a comparative word ("stricter", "higher",
...), the tied candidate positioned *nearest* that word in the same
sentence wins (proximity, not mere presence — a sentence like "MATH 301 is
stricter than CSEN 301" names both entities, so nearest-to-the-adjective
correctly recovers the grammatical subject). With no such signal at all,
the honest result is a clarification question naming the tied candidates
— never a guess.

### Topic transitions

`ReferenceResolver` classifies every question as CONTINUATION (no new
entity named, or it matches the current topic), RELATED (a different
entity than the current topic, not previously seen), RETURN (an explicit
"back to X" phrase, or a course code matching an *older* topic-history
entry), or NEW (no topic history exists at all — checked *before* the
"no entity named" continuation default, fixing a real bug where a
genuinely first-ever question was wrongly classified as a continuation).
RELATED is an honest, documented best-effort middle case, not a claim of
precise topic modeling.

### Orchestrator integration (`app/ai/orchestrator.py`)

`_resolve_context()` now tries `ReferenceResolver.resolve()` first. A
confident match builds `ContextResolution` deterministically (a
word-boundary substitution for pronouns, e.g. "its prerequisites" →
"MATH 301's prerequisites"; an appended clause for ordinal/relational
matches, which verification's word-overlap checks handle more reliably
than a grammatically spliced sentence) and **skips the LLM call
entirely**. A genuinely ambiguous match sets `needs_clarification` +
`clarification_question` on `ContextResolution` (new optional fields) and
both `process_message()`/`process_message_stream()` short-circuit
immediately after context resolution — before memory retrieval or
generation — returning the clarification question as the answer,
mirroring the exact `_save_and_finish()` shape Phase 8's
insufficient-evidence gate already established. Only when no explicit
reference pattern is detected does this fall through to the unchanged
`QueryRewriter.resolve()` LLM tier.

### What's real vs. explicitly out of scope

- **Real**: course-code entity tracking, numbered/bulleted answer-item
  tracking, pronoun/ordinal/relational resolution with a hard confidence
  floor, topic-transition classification, the mention-count and
  comparative-word tie-breaks (both are documented heuristics, not claims
  of general NLU).
- **Out of scope, by design**: no person/location/event/facility/deadline
  entity kinds — there is no real, deterministic detection signal for
  them in the corpus today, and adding pattern-matching with nothing real
  behind it would repeat the exact "guessed course code" mistake Phase 8
  found and fixed. "there"/"here" are deliberately not resolved
  deterministically (no location-type entity exists to resolve them to)
  and fall through to the LLM tier. Arabic ordinal/pronoun words are not
  added to the deterministic pattern sets — Section 20 of the Phase 9
  brief explicitly scoped this as a measured evaluation area, not a
  request to build Arabic NLP; mixed-language input falls through to the
  LLM tier, whose actual behavior is measured, not assumed.
- **Configuration** (`app/config.py`/`.env.example`):
  `DIALOGUE_MAX_TRACKED_ENTITIES` (8), `DIALOGUE_MAX_TOPIC_HISTORY` (5),
  `DIALOGUE_MAX_ANSWER_ITEMS` (10), `DIALOGUE_RESOLUTION_CONFIDENCE_HIGH`
  (0.75), `DIALOGUE_RESOLUTION_CONFIDENCE_LOW` (0.35).

## Bounded Planning

Phase 10 added a bounded planner/executor for the minority of questions
that genuinely need multi-step evidence-gathering — "Can I graduate if I
failed CSEN 301, withdrew from MATH 301, and still need 6 credits?" needs
evidence from several distinct sub-questions before an honest answer is
possible; a single-shot retrieval embeds the whole compound sentence as
one blurry query. This is deliberately **not** a new "agent brain" — it's
a pre-stage that changes how many rounds of evidence-gathering happen for
hard questions, while every downstream mechanism (conflict resolution,
insufficient-evidence gating, citations, verification, revision/fallback)
stays completely unchanged.

### The planning decision (`app/ai/planning/decision.py`)

`should_plan()` is fully deterministic — no LLM call, cheap enough to run
on every request. It fires only when the *resolved* question (already
past Phase 9's reference resolution) shows a real multi-hop signal: two
or more distinct course codes plus a conjunction and a conditional
marker ("if", "can I", "does X affect Y", ...), or a single course code
combined with an explicit graduation/credit conditional (the brief's own
"does failing X affect graduation?" shape — still genuinely two-hop with
only one named entity). A plain "Compare MATH 301 and CSEN 202" (two
entities, no conditional) does **not** trigger planning — the existing
comparison pipeline already handles that with one retrieval round.

### Decomposition (`app/ai/planning/decomposer.py`)

Deterministic tier first: one retrieval step per distinct course code
(query phrasing shaped by keywords present — "fail" → a failure-policy
query, "withdr" → a withdrawal-policy query), one retrieval step for
graduation/credit requirements when that topic is present, one
calculation step when the question contains literal arithmetic notation
the existing calculator can evaluate, and one memory step when the
question contains a self-referential marker ("based on what I told
you...").

Only when this produces fewer than 2 real steps does a bounded, JSON-mode
`LLM_MODEL_LIGHT` call propose a short list of natural-language
sub-questions — mirroring the exact "deterministic first, LLM only for
the genuinely ambiguous case" precedent already used twice in this
codebase (intent classification, Phase 9's reference-resolution
fallback). **The LLM's only output channel is a bounded list of
sub-question strings** — it never names a tool or executes anything; each
proposed sub-question becomes one `knowledge_search` step, which still
goes through the same validation as any deterministically-produced step
before it can run.

### Validation (`app/ai/planning/validator.py`)

A generated plan is executed only after passing every check: step count
within `PLANNER_MAX_STEPS`, every named tool actually registered in the
real `ToolRegistry`, no dangling or circular dependencies, no duplicate
`(tool, input)` step, no retrieval/calculation step with empty input. An
invalid plan is never run — the caller falls back to the existing
single-shot pipeline instead.

### Execution (`app/ai/planning/executor.py`)

Every step runs through the **same** `ToolRegistry` and the **same**
per-request `ToolCallBudget` the orchestrator already creates — never a
second execution path, so Phase 4's duplicate-call blocking and hard call
cap apply uniformly whether a tool call came from planning or the normal
path. Each retrieval step's result is classified into an evidence-gap
status (`SUFFICIENT` / `INSUFFICIENT` / `NOT_FOUND` / `FAILED`); an
insufficient result gets exactly one bounded, reasoned replan (a
broadened, *provably different* query — never a blind repeat) before
moving on. Memory-step evidence is kept in a separate field, never
merged into document evidence/citations (Section 11's explicit
memory-vs-institutional-knowledge distinction) — folded instead into the
same memory-guidance channel Phase 3's `_retrieve_memories()` already
uses. Hard budgets (`PLANNER_MAX_STEPS`, `PLANNER_MAX_TOOL_CALLS`,
`PLANNER_MAX_RETRIEVAL_ROUNDS`, `PLANNER_MAX_REPLANS`, `PLANNER_TIMEOUT`)
stop execution and return whatever evidence was gathered so far — never
an unbounded loop.

The plan's merged evidence is handed to the **unchanged**
`build_context()` → generation → `VerificationService` pipeline exactly
as a single-shot `retrieve_documents()` result would be — real
verification happens exactly once, downstream, never duplicated inside
the planner itself.

### Independent steps are identified, not parallelized

The executor's dependency graph correctly identifies which steps are
independent, but execution stays sequential — a deliberate, documented
scope choice (this is a low-QPS local app; a few bounded sequential tool
calls cost milliseconds, not seconds, so a thread/async pool wasn't
justified by real latency savings).

### What's real vs. explicitly out of scope

- **Real**: deterministic decision gate, deterministic decomposition
  (course/graduation/calculator/memory triggers), a bounded validated LLM
  decomposition fallback, real validation against the live tool registry,
  bounded execution reusing existing tool/budget infrastructure, one
  bounded replan per failing step, hard termination conditions.
- **Known, honest limitations**: keyword-based query shaping (fail/
  withdraw) is question-global, not per-clause — a question mentioning
  both "fail" and "withdraw" shapes every course step with the
  fail-flavored phrasing. Real conflict detection between multiple
  gathered sources stays entirely in the existing (unchanged)
  `context_manager.resolve_conflicts()`, run downstream on the plan's
  merged evidence — the executor does not duplicate that per-step.
  Decomposition scope mirrors Phase 9's course/topic-only entity scope —
  no general-purpose question decomposition beyond course codes,
  graduation/credit topics, arithmetic, and self-referential memory
  cues. Sequential, not parallel, execution (see above).
- **Configuration** (`app/config.py`/`.env.example`): `PLANNER_ENABLED`
  (true), `PLANNER_MAX_STEPS` (6), `PLANNER_MAX_TOOL_CALLS` (6),
  `PLANNER_MAX_RETRIEVAL_ROUNDS` (4), `PLANNER_MAX_REPLANS` (2),
  `PLANNER_TIMEOUT` (20.0s). `MAX_TOOL_CALLS_PER_REQUEST` (Phase 4) was
  raised from 5 to 10 so a planned request's tool calls don't trip the
  shared, request-wide cap before the planner's own stricter sub-budget
  even applies — Phase 4's own docstring anticipated exactly this
  ("a safety net for future multi-step workflows").

## Authentication & Multi-User

GUC Friend requires a real account. `app/auth/` is a small, self-contained
package (mirroring the project's existing per-domain-database-class pattern)
that replaced the old single-local-identity placeholder (`app/memory/identity.py`,
now removed) throughout Phases 1–6.

### Identity

- **Registration/login**: `POST /auth/register` and `POST /auth/login` take a
  plain JSON `{"email", "password"}` body (no OAuth/social login, no
  `python-multipart`/form-encoded convention) and return
  `{"access_token", "token_type": "bearer", "user": {...}}`. Passwords are
  hashed with `bcrypt` directly (not `passlib`, which has known
  compatibility issues with newer `bcrypt` releases) — never stored or
  returned in plaintext.
- **Tokens**: a JWT (`PyJWT`), signed with `JWT_SECRET_KEY`, carrying
  `sub` (user id), `email`, `role`, and `exp`. Sent as
  `Authorization: Bearer <token>` on every request; `GET /auth/me` returns
  the current user. There is no refresh-token flow yet — a token simply
  expires after `JWT_EXPIRE_MINUTES` and the user logs in again. Designed to
  make email verification, password reset, and SSO addable later without
  reworking this shape — none of that is implemented now.
- **Identity is never trusted from the client** — every route derives the
  current user from the verified JWT via the `get_current_user` FastAPI
  dependency, never from a client-supplied id/header.

### Authorization — user data isolation

- **Chats** gained a nullable `user_id` column (safe, idempotent
  `ALTER TABLE`, same migration pattern used for every earlier schema
  change). Every chat operation is scoped to the caller's `user_id`.
  **A chat that exists but belongs to someone else is indistinguishable
  from one that doesn't exist at all** — both return `404`, never `403` —
  so a client can't even confirm another user's chat exists by probing IDs.
- **Messages** aren't separately owned — they're always reached through
  their parent chat, so the chat's ownership check is the one, sufficient
  gate.
- **Memory** was already fully user-scoped since Phase 3 (`MemoryService`
  always took an opaque `user_id: str`); Phase 7 only changed *what value*
  flows in as that id — a real JWT-derived id instead of the old local UUID.
- **Pre-auth chats are preserved, not deleted.** They keep `user_id = NULL`
  (inaccessible through the authenticated API, correctly — they belong to no
  one) until the very first user ever registers, at which point
  `AuthService.register()` claims them automatically
  (`ChatDatabase.claim_orphaned_chats()`) so earlier development data doesn't
  become permanently orphaned.
- See `backend/tests/test_authorization.py` for the actual proof: two real
  registered users, one HTTP call each, confirming user A cannot read,
  rename, delete, or inject messages into user B's chat, and cannot delete
  or see user B's memory.

### Rate limiting

A small `RateLimiter` interface (`app/core/rate_limit.py`) with an
in-memory, fixed-window implementation, applied per-route via a FastAPI
dependency (`Depends(rate_limit("auth"|"api"|"ai"))`) rather than one global
limit — different endpoint tiers carry different limits (see the
config table). `"auth"` is keyed by client IP (brute-force protection before
any identity exists); `"api"`/`"ai"` are keyed by the authenticated user id.
The interface is what would let a future `RedisRateLimiter` be a drop-in
swap — Redis isn't introduced now, since a single in-memory process is
genuinely sufficient at this project's scale.

### CORS & security headers

`CORS_ALLOWED_ORIGINS` (comma-separated) replaces the old hardcoded
dev-only origin list — defaults preserve today's local dev behavior, but
production deployments must set this explicitly and must never use `*`
(the API already sends credentials/Authorization headers, which CORS
disallows combining with a wildcard origin anyway). Additional security
headers (CSP, HSTS, `X-Content-Type-Options`, etc.) were deliberately not
added this phase — this is still an API consumed by one first-party SPA
during local/small-scale deployment, not a multi-origin public API serving
HTML, so the highest-value header (correct CORS) was prioritized over
adding headers with no concrete threat they address yet.

### Errors, request IDs & logging

Every response — success or error — carries an `X-Request-ID` header.
Every error response uses one consistent envelope:
```json
{"error": {"code": 404, "message": "Chat not found.", "request_id": "..."}}
```
Unhandled exceptions are logged in full server-side (`unhandled_exception`,
with the request id and path) but the client only ever sees a generic,
sanitized message — never a stack trace, DB detail, or provider internal.
Passwords, JWTs, full conversations, and memory content are never logged —
only ids, counts, decisions, and latency (a pattern already established in
Phase 3/4/5's own logging and simply carried forward here).

### Health & readiness

- `GET /health` — process-alive only, no dependency calls, always cheap.
- `GET /ready` — checks the database, the local embedding model, and that
  `GROQ_API_KEY` is configured; returns `503` if anything is missing. Never
  makes a real Groq call or embedding inference — readiness must stay cheap.
Neither route requires authentication.

### Analytics (foundation only)

A `request_logs` table (`app/core/analytics.py`) records one row per
request: endpoint, method, user id, status code, latency, and error
category. No dashboard exists yet, and token usage is **not** estimated
here either — consistent with Phase 6's own finding that `LLMProvider`
doesn't currently capture real usage, inventing a number would violate the
same rule.

### Admin role (infrastructure only)

`User.role` is `"user"` or `"admin"`, with a `require_admin` dependency
available for future use. **No admin endpoints exist** — no dashboard, no
private-conversation browsing — this phase only lays the groundwork.

### Database & migrations

Still SQLite, still `guc_friend.db`, still the same idempotent
`PRAGMA table_info` + `ALTER TABLE` migration style used for every earlier
schema change — formalized into a shared `ensure_column()` helper
(`app/db_utils.py`) rather than introducing Alembic or another migration
framework for a SQLite-only project. This remains the recommended
"SQLite-first, Alembic-ready" path if/when a real multi-instance Postgres
deployment is ever adopted — not attempted now.

## Troubleshooting

- **"I couldn't search the GUC knowledge base right now"** — check the
  backend terminal for a traceback; likely Chroma or the embedding model
  failed to load.
- **Answer looks stale / ignores a document you just added** — you probably
  need to restart the backend (see "Managing the knowledge base" above).
- **Frozen input box that won't accept text** — hard refresh the page
  (F5). A hung request from before a backend restart can leave stale React
  state in an already-open tab; `Ctrl+R` clears it.
- **Two backend processes seem to be fighting over responses** — see the
  Windows orphan-worker note above; kill every matching `python.exe`
  process explicitly and start one fresh instance.
