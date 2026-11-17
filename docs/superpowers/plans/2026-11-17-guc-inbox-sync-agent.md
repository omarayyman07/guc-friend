# GUC Inbox Sync Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A standalone Windows sync agent pushes the owner's GUC Inbox (body plus PDF/DOCX text) into a per-user, token-authenticated mail store in GUC Friend, which answers from it with email citations.

**Architecture:** `mail_agent/guc_mail_agent/` is a deterministic Python CLI. It reads EWS (read-only) with credentials from Windows Credential Manager and POSTs JSON batches over HTTPS. `backend/app/mail/` stores per-user messages/chunks in `guc_friend.db`, authenticates the agent with a hashed revocable ingest token, and exposes a `mail_search` tool that the orchestrator folds into the memory channel.

**Tech Stack:** Python 3.12, FastAPI, SQLite, fastembed (existing), numpy (existing via fastembed), `exchangelib`, `keyring`, `pypdf`, `python-docx`, `httpx`, React.

**Spec:** `docs/superpowers/specs/2026-11-17-guc-email-sync-design.md`

## Global Constraints

- The GUC password never reaches the backend. No pass-the-hash, no NT hashes, anywhere.
- Secrets (GUC password, ingest token) live only in Windows Credential Manager via `keyring`, service name `GUC Friend Mail Agent`. Never in files, logs, argv or source.
- Logs never contain subjects, bodies, email addresses, passwords or tokens.
- EWS wrapper is read-only: only list-by-time-range and fetch-item.
- Ingest token format `gfm_` + `secrets.token_urlsafe(32)`, stored as SHA-256 hex only, one active per user.
- Limits: ≤20 emails/request; body ≤50,000 chars; attachment text ≤100,000 chars; ≤10 attachments/email; attachment file ≤15 MB; mail prompt block ≤4 chunks / 3,000 chars.
- Defaults: `history_days=180`, `interval_seconds=120`, incremental overlap 10 minutes.
- Pilot gate `MAIL_SYNC_ALLOWED_EMAILS`; empty = off.
- Tests never touch the real Credential Manager, the real GUC server, or Groq (except the existing Groq-dependent suites).

## Review Focus

- An email with no text body (HTML-only or empty) → ingested with its subject/header only, not dropped or crashed. *(Task 2 test `test_ingest_header_only_email`)*
- The agent's clock or the server's clock is skewed → the overlap window still catches mail. *(Task 6 test `test_incremental_overlap_catches_late_item`)*
- A corrupt or encrypted PDF attachment → skipped with a counted warning, rest of the email still sent. *(Task 5 test `test_corrupt_pdf_is_skipped`)*
- The token is revoked mid-import → agent stops uploading, keeps its high-water mark unadvanced for unsent items. *(Task 6 test `test_401_stops_and_does_not_advance`)*
- Task Scheduler restarts the agent after a mailbox auth failure → no new sign-in attempt. *(Task 6 test `test_needs_reconnect_blocks_mailbox_calls`)*

---

### Task 1: MailDatabase + ingest tokens

**Files:**
- Create: `backend/app/mail/__init__.py`, `backend/app/mail/database.py`, `backend/app/mail/tokens.py`
- Test: `backend/tests/test_mail_database.py`

**Interfaces:**
- Produces: `MailDatabase(db_path: Path | None = None)` with
  `create_token(user_id) -> str` (returns plaintext once, revokes prior),
  `resolve_token(token: str) -> str | None` (user_id; updates `last_used_at`),
  `revoke_tokens(user_id) -> int`, `token_info(user_id) -> dict | None`,
  `insert_message(user_id, external_id, subject, sender_name, sender_email, received_at, chunks: list[tuple[str, str, bytes]]) -> bool` (False if duplicate; chunks = (part_label, text, embedding_bytes)),
  `get_chunks(user_id) -> list[dict]` (id, message_id, text, embedding bytes, subject, sender_name, received_at),
  `stats(user_id) -> dict` (`message_count`, `last_ingest_at`),
  `delete_all(user_id) -> int`.
  `tokens.py`: `generate_token() -> str`, `hash_token(token) -> str`.

- [ ] Step 1: Tests: `test_token_shown_once_stored_hashed` (raw token absent from DB file bytes), `test_new_token_revokes_old`, `test_revoked_token_does_not_resolve`, `test_insert_dedupes_by_external_id`, `test_user_b_cannot_see_user_a_chunks`, `test_delete_all_only_affects_owner`.
- [ ] Step 2: Run `python -m pytest tests/test_mail_database.py -q`. Expected: import error.
- [ ] Step 3: Implement, mirroring `MemoryDatabase` (`_connect`, `ensure_column`). Delete chunks then messages explicitly (no FK pragma in this project).
- [ ] Step 4: Run. Expected: pass.

### Task 2: MailService (ingest, search, status, delete) + config

**Files:**
- Create: `backend/app/mail/service.py`, `backend/app/mail/models.py`
- Modify: `backend/app/config.py`, `.env.example`
- Test: `backend/tests/test_mail_service.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: models `IngestAttachment(filename: str, text: str)`, `IngestEmail(external_id, subject, sender_name, sender_email, received_at: datetime, body_text: str = "", attachments: list[IngestAttachment] = [])` with the Global caps as Pydantic `max_length`s, `IngestBatch(emails: list[IngestEmail], max 20)`, `MailContext(context_text: str = "", citations: list[dict] = [])`.
  `MailService(embedding_model, database: MailDatabase | None = None)`: `ingest(user_id, batch) -> dict` (`accepted`, `duplicates`), `search(user_id, query) -> MailContext`, `status(user_id) -> dict`, `delete_all(user_id) -> dict`, `is_allowed(user_email) -> bool`.
  Config: `MAIL_SYNC_ALLOWED_EMAILS`, `MAIL_MIN_RELEVANCE` (default 0.55), `MAIL_TOP_K` (4), `MAIL_CONTEXT_MAX_CHARS` (3000).
- [ ] Step 1: Tests with the real `EmbeddingModel` (same as `test_memory_retriever.py`): `test_ingest_then_search_finds_relevant_email` (asserts the citation `{type:"email", document: subject, sender, received_at, page: None}`), `test_irrelevant_query_returns_empty`, `test_ingest_header_only_email`, `test_search_is_user_scoped`, `test_delete_all_clears_cache`, `test_is_allowed_empty_list_means_off`.
- [ ] Step 2: Run. Expected: fail.
- [ ] Step 3: Implement. Chunk `"Subject: … | From: … | Date: …\n" + text` at ~1000 chars with 150 overlap, body then each attachment (`part_label` = `body` or filename). Embeddings as `np.float32` bytes. Per-user cache `{user_id: (ids, matrix, rows)}` invalidated on ingest/delete. Context block lines: `[Email · {subject} · {sender} · {date}{ · attachment: name}]\n{text}`.
- [ ] Step 4: Run. Expected: pass.

### Task 3: API routes + ingest-token auth

**Files:**
- Modify: `backend/app/main.py`, `backend/app/core/rate_limit.py` (add `"mail_ingest"` bucket, `RATE_LIMIT_MAIL_INGEST_PER_MINUTE` default 30)
- Create: `backend/app/mail/dependencies.py`
- Test: `backend/tests/test_mail_api.py`

**Interfaces:**
- Produces: `get_ingest_user(request) -> str` (Bearer `gfm_…` only; 401 otherwise, also for JWTs). Routes: `GET /mail/status` → `{available, token_active, token_created_at, token_last_used_at, message_count, last_ingest_at}`; `POST /mail/token` → `{token}` (403 if not allowed); `DELETE /mail/token`; `DELETE /mail` → `{deleted_messages}` and revokes token; `GET /mail/ingest/ping` → `{ok: true}`; `POST /mail/ingest` (body `IngestBatch`) → `{accepted, duplicates}`.
- [ ] Step 1: Tests: `test_status_unavailable_when_not_allowlisted`, `test_token_create_and_ping`, `test_jwt_rejected_on_ingest`, `test_ingest_token_rejected_on_chats_route`, `test_ingest_then_delete_all_revokes_token`, `test_two_users_isolated_via_api` (uses `real_auth`), `test_oversize_batch_rejected_422`. Patch the allowlist via monkeypatch on the service.
- [ ] Step 2: Run. Expected: fail.
- [ ] Step 3: Implement; construct `mail_service = MailService(retriever.embedding_model)` once at startup.
- [ ] Step 4: Run. Expected: pass.

### Task 4: Answer pipeline + citations + frontend source pill

**Files:**
- Create: `backend/app/ai/tools/mail_search.py`
- Modify: `backend/app/ai/orchestrator.py` (constructor `mail_service=None`; `_retrieve_mail`; both `process_message` and `process_message_stream`), `backend/app/main.py`, `frontend/src/App.jsx` (source pill)
- Test: `backend/tests/test_orchestrator_mail.py`

**Interfaces:**
- Consumes: `MailService.search`, `MailContext`.
- Produces: `MAIL_BLOCK_HEADER` (in `app/mail/service.py`). Orchestrator merges mail guidance into `memory_guidance`, mail text into `memory_text`, appends `mail_context.citations` to `sources`, and treats `mail_context.citations` as evidence for the "no documents" / insufficient-evidence gates.
- [ ] Step 1: Tests: `test_greeting_never_calls_mail_search` (log capture: no `tool_started tool=mail_search`), `test_knowledge_question_includes_email_citation` (seed mail via service, call `/ask` with a question only the email answers; assert an `email`-type source; tolerate a Groq 429 the way existing orchestrator tests do), `test_other_user_never_gets_owner_email_citation`.
- [ ] Step 2: Run. Expected: fail.
- [ ] Step 3: Implement. Frontend: a source with `type === "email"` renders `Email · {document} · {date}`.
- [ ] Step 4: Run, plus `npm test`. Expected: pass.

### Task 5: Agent core: config, secrets, state, attachments

**Files:**
- Create: `mail_agent/requirements.txt` (`exchangelib`, `keyring`, `httpx`, `pypdf`, `python-docx`, `pytest`, pinned), `mail_agent/guc_mail_agent/{__init__,config,secrets,state,attachments}.py`, `mail_agent/tests/conftest.py` (in-memory keyring backend, temp dirs)
- Test: `mail_agent/tests/test_core.py`

**Interfaces:**
- Produces: `AgentConfig(server_url, mailbox_email, username, history_days=180, interval_seconds=120)` with `load(path)` / `save(path)` (rejects non-https unless localhost); `config_dir()`, `state_dir()`. `secrets.py`: `set_password(username, pw)`, `get_password(username) -> str | None`, `set_ingest_token(t)`, `get_ingest_token()`, `forget(username)`. `StateStore(path)`: `is_processed(id)`, `mark_processed(ids)`, `get/set high_water_mark`, `get/set window_start`, `get/set needs_reconnect`. `extract_attachment_text(filename, data: bytes) -> str | None`.
- [ ] Step 1: Tests: `test_config_rejects_http_remote`, `test_secrets_roundtrip_in_fake_keyring`, `test_config_file_contains_no_secret`, `test_state_persists_processed_ids`, `test_pdf_and_docx_extracted`, `test_corrupt_pdf_is_skipped`, `test_oversize_attachment_skipped`, `test_unsupported_type_skipped`.
- [ ] Step 2: Run `python -m pytest mail_agent/tests -q`. Expected: fail.
- [ ] Step 3: Implement.
- [ ] Step 4: Run. Expected: pass.

### Task 6: Agent sync engine, mailbox adapter, uploader

**Files:**
- Create: `mail_agent/guc_mail_agent/{mailbox,uploader,sync,logging_setup}.py`
- Test: `mail_agent/tests/test_sync.py`

**Interfaces:**
- Produces: `MailboxItem(external_id, subject, sender_name, sender_email, received_at, body_text, attachments: list[tuple[str, bytes]])`. `Mailbox` protocol: `list_ids(start, end) -> list[tuple[str, datetime]]` (ascending), `fetch(ids) -> list[MailboxItem]`. `EwsMailbox(mailbox_email, username, password, server="mail.guc.edu.eg")`. `MailboxAuthError`. `Uploader(server_url, token, client: httpx.Client | None)`: `ping()`, `upload(emails: list[dict]) -> dict`; raises `TokenRevoked` on 401, `UploadError` otherwise. `SyncEngine(config, state, mailbox_factory, uploader, now=…)`: `run_once() -> dict` (`fetched`, `uploaded`, `duplicates`, `skipped`, `status`).
- [ ] Step 1: Tests (fake mailbox and a fake uploader):
  - `test_initial_import_respects_history_days`
  - `test_incremental_overlap_catches_late_item`
  - `test_already_processed_not_refetched`
  - `test_backfill_on_history_extension`
  - `test_needs_reconnect_blocks_mailbox_calls`
  - `test_auth_error_sets_needs_reconnect`
  - `test_401_stops_and_does_not_advance`
  - `test_logs_contain_no_subject_or_secret` (caplog)
  - `test_end_to_end_into_backend`: an `httpx.Client` over the backend app's ASGI transport; email searchable afterwards.
- [ ] Step 2: Run. Expected: fail.
- [ ] Step 3: Implement. Upload in batches of 20. Advance the high-water mark only to the newest `received_at` among confirmed items. `EwsMailbox` uses `Credentials`, `Configuration(server=…, auth_type=NTLM)`, `Account(..., autodiscover=False, access_type=DELEGATE)`, `inbox.filter(datetime_received__gte=…, datetime_received__lt=…).only('id','datetime_received').order_by('datetime_received')`, `account.fetch(ids)`. It maps `UnauthorizedError` → `MailboxAuthError`.
- [ ] Step 4: Run. Expected: pass.

### Task 7: CLI, Task Scheduler, frontend inbox panel, docs

**Files:**
- Create: `mail_agent/guc_mail_agent/{cli,__main__,scheduler}.py`, `mail_agent/README.md`
- Modify: `frontend/src/App.jsx`, `frontend/src/App.css`, `frontend/src/App.test.jsx`, `CLAUDE.md` (appended section)
- Test: `mail_agent/tests/test_cli.py`

**Interfaces:**
- Produces: commands `setup | once | run | status | forget | install-task | uninstall-task`. `scheduler.build_task_xml(python_exe: str) -> str` (logon trigger, `RestartOnFailure` interval PT1M count 999, `pythonw.exe -m guc_mail_agent run`). Frontend `InboxPanel` uses the Task 3 routes.
- [ ] Step 1: Tests: `test_task_xml_has_restart_and_no_secret`, `test_setup_stores_via_keyring_not_files` (getpass monkeypatched, fake mailbox/ping), `test_forget_removes_secrets_and_state`. Frontend: `inbox panel hidden when unavailable`, `create token shows it once`, `delete all asks for confirmation`.
- [ ] Step 2: Run. Expected: fail.
- [ ] Step 3: Implement.
- [ ] Step 4: Run full suites: backend deterministic, `npm test -- --pool=forks`, `npm run build`, `python -m pytest mail_agent/tests`. Expected: all pass.
