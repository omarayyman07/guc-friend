# GUC Friend — Launch Readiness Checklist

_Assessed: 2026-09-10 (Phase 12). Legend: **PASS** / **PARTIAL** /
**FAIL** / **N/A**._

This is an honest assessment for a **small-scale / pilot** launch (one
faculty, a class, a student-services desk). It is **not** ready for an
unattended university-wide public launch — see the blockers at the end.

---

## SECURITY

| Item | Status | Notes |
|---|---|---|
| Secrets in env vars, not committed | PASS | `GROQ_API_KEY`, `JWT_SECRET_KEY` via env; `.gitignore` covers `.env`. |
| Real authentication | PASS | JWT (PyJWT), bcrypt password hashing, `get_current_user` on every non-infra route. |
| Per-user data isolation | PASS | Chats + memory are user-scoped; a mismatched owner is `404`, never `403`. Proven in `test_authorization.py` / `test_memory_isolation.py` with two real users. |
| Admin functionality protected | PASS | `GET /admin/metrics` is `require_admin`-gated (Phase 12). |
| Rate limiting | PASS | Per-IP on auth routes, per-user on API/AI routes (`InMemoryRateLimiter`, fixed-window). Single-process only. |
| Input validation | PASS | Pydantic models on every request; `MAX_QUESTION_LENGTH`, history caps. |
| Errors sanitized (no stack traces to users) | PASS | Uniform `{"error": {...}}` envelope; details only in server logs. |
| Production CORS | PARTIAL | `CORS_ALLOWED_ORIGINS` is configurable; defaults to localhost. Must be set for a real deployment. |
| Prompt-injection resistance | PARTIAL | Retrieved documents and memories are framed as data, never instructions; rendered through injection-safe formatters. This is strong framing, not a hard guarantee against every adversarial input. |
| Secret-rotation / refresh tokens / password reset | FAIL | Not implemented. A lost token is valid until expiry; there is no self-service password reset. |
| Dependency/vulnerability scanning in CI | FAIL | No CI pipeline exists. |

## RELIABILITY

| Item | Status | Notes |
|---|---|---|
| Backend starts cleanly, `/health` + `/ready` | PASS | `/ready` checks DB, embedding model, `GROQ_API_KEY`. |
| Graceful degradation when Groq fails | PASS | Retrieval/generation exceptions are caught; user gets a clear failure message, conversation is saved. |
| Memory failure is non-fatal | PASS | Extraction runs as a background task after the response; retrieval returns empty on any error. |
| Verification failure is non-fatal | PASS | `VerificationService` fails open to the system prompt's grounding rules. |
| Bounded planner (no unbounded loops) | PASS | Hard caps on steps, tool calls, retrieval rounds, replans, wall-clock time. |
| Automated test suite | PASS | ~590 backend tests; deterministic subset (~525) green. Frontend 15 tests + build. |
| Load / concurrency testing | FAIL | Never performed. `InMemoryRateLimiter` and the SQLite backend are single-process assumptions. |
| Backups / disaster recovery | FAIL | No automated backup of `guc_friend.db` / `chroma_db`. |
| Monitoring / alerting | PARTIAL | Structured logs + `GET /admin/metrics` + `manage.py metrics` exist. No external alerting. |

## AI QUALITY

| Item | Status | Notes |
|---|---|---|
| Grounded answers (knowledge base is authority) | PASS | System prompt + per-sentence/numeric verification + citation checks. Memory never overrides GUC documents. |
| Honest refusal when evidence is thin | PASS | Score-gated insufficient-evidence check + verification fallback; `CRITICAL PRODUCT RULE` upheld. |
| Simple questions stay fast / cheap | PASS | Greeting & confident calculation: zero retrieval, zero LLM generation. Ordinary knowledge question: 1 classify (deterministic) + 1 generation + deterministic verification. Planner fires only on genuine multi-hop questions. |
| Follow-up / conversational reference resolution | PASS (bounded) | Deterministic resolver for pronouns/ordinals/relational phrases; genuine ambiguity → clarification, never a guess. Course/topic scope only. |
| No chain-of-thought exposure | PASS | Internal reasoning, scores, intent, pipeline are logged, never returned to the client. |
| Integrated evaluation | PASS | 84-case golden dataset, 98.8% offline pass rate; 8 adversarial cases at 100%. |
| Known persistent failure | PARTIAL | `MEM-002`: `bge-small` embeddings don't reliably separate a topically-unrelated short memory from an attendance question. Documented, not hidden; low real-world impact (a stray memory line, never a fabricated GUC fact). |
| Live end-to-end quality measurement | PARTIAL | Groq's daily token quota was exhausted for most of this session; live spot-checks were run where quota allowed, full live eval was not. |

## KNOWLEDGE

| Item | Status | Notes |
|---|---|---|
| Ingestion is practical (no code per document) | PASS | `python manage.py ingest <file|dir>`; PDF/DOCX/TXT/MD/CSV/JSON/XLSX. |
| Metadata extraction | PASS | Deterministic (course code, type, version, section headings). |
| Duplicate / orphan detection | PASS | `manage.py check` flags vector-store entries with no registry record. |
| Corpus breadth | FAIL | 6 documents. Most GUC domains are MISSING — see `docs/COVERAGE.md`. This is the biggest limiter on usefulness. |
| Supersession / historical queries | PARTIAL | Mechanism is real and tested; corpus has zero superseding pairs today. |

## PRODUCT / UX

| Item | Status | Notes |
|---|---|---|
| Coherent single assistant (no subsystem leakage) | PASS | User never sees "RAG", "planner", "intent", scores. |
| Streaming answers, markdown rendering | PASS | |
| Source display (user-friendly, no internal scores) | PASS | Grouped document + page pills. |
| Feedback mechanism | PASS | 👍/👎 with a reason picker (incorrect / missing info / unclear / wrong source / tech failure), persisted to `feedback` table. |
| Mobile / responsive | PASS | Off-canvas sidebar drawer + backdrop below 768px; narrow-screen padding/label fixes below 480px. |
| Accessibility | PARTIAL | aria-labels on icon buttons, `aria-live` on messages, visible focus rings. No full screen-reader audit. |
| Error messaging to users | PASS | Timeout / network / 404 / 4xx / 5xx distinguished; "your conversation was saved" reassurance. |
| Onboarding / help text | PARTIAL | Greeting explains the assistant; no dedicated "what can I ask" guide in-product. |

## OPERATIONS

| Item | Status | Notes |
|---|---|---|
| Config via env, documented | PASS | `.env.example` lists every knob with defaults. |
| Observability endpoint for the operator | PASS | `GET /admin/metrics` + `manage.py metrics`: request volume, success/error split, latency p50/p95/max, intent & pipeline distribution, planner-activation rate, feedback tallies. |
| Structured request logging | PASS | Per-request event sequence with a shared `request_id`; one analytics row per request (now including pipeline / tool-calls / intent). |
| Cost control / LLM-call visibility | PARTIAL | Call counts and pipeline mix are visible via analytics; **token usage is not captured** (`LLMProvider` discards `response.usage`) and is honestly reported as unavailable rather than estimated. |
| Deployment runbook | FAIL | No documented deploy process; Windows `uvicorn --reload` dev notes only. |
| CI/CD | FAIL | None. |

---

## Non-PASS items by severity

### CRITICAL (must fix before any real launch)

1. **Corpus breadth (KNOWLEDGE / FAIL).** With 6 documents the
   assistant declines most real questions. Not a safety risk, but the
   product is not meaningfully useful until more GUC documents are
   ingested. _Fix: ingest academic regulations, the student handbook,
   the academic calendar, more syllabi. Data task, no code._
2. **Production CORS not set (SECURITY / PARTIAL).** Defaults to
   localhost; must be configured for the real frontend origin.
3. **Backups / DR (RELIABILITY / FAIL).** A corrupted or deleted
   `guc_friend.db` / `chroma_db` is unrecoverable. _Fix: scheduled file
   backup before launch._

### HIGH (fix soon after a pilot launch)

4. **Load / concurrency testing (RELIABILITY / FAIL)** — and the
   single-process assumptions (`InMemoryRateLimiter`, SQLite) that a
   real load test would expose.
5. **Password reset / token revocation (SECURITY / FAIL).**
6. **No CI/CD or dependency scanning (SECURITY + OPERATIONS / FAIL).**
7. **Token-usage / cost tracking (OPERATIONS / PARTIAL)** — needs a
   small `LLMProvider` change to capture `response.usage`.
8. **Deployment runbook (OPERATIONS / FAIL).**

### NON-BLOCKING (known, acceptable for a pilot)

9. `MEM-002` embedding-calibration property (AI QUALITY / PARTIAL) —
   documented, low impact.
10. Prompt-injection resistance is framing, not a hard guarantee
    (SECURITY / PARTIAL) — the honest state of any LLM system.
11. Supersession unused by the current corpus (KNOWLEDGE / PARTIAL).
12. Accessibility not fully audited (PRODUCT / PARTIAL).
13. No in-product "what can I ask" guide (PRODUCT / PARTIAL).
14. Live end-to-end eval incomplete this pass due to Groq quota
    (AI QUALITY / PARTIAL).
15. Monitoring has no external alerting (RELIABILITY / PARTIAL).
