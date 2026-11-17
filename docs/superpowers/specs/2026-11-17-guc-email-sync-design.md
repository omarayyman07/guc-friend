# GUC inbox sync: personal sync agent (approved design)

Status: approved by the owner 2026-11-17. A pilot on the owner's
account.

## Intent

GUC Friend should answer from the owner's GUC email (course logistics,
announcements, TA notices, attached handouts) automatically, **without
GUC Friend's backend ever holding a GUC credential**.

## Why this shape (approaches considered)

GUC mail is on-prem **Exchange Server 2019 CU15** (`mail.guc.edu.eg`).
There's no Microsoft 365 mailbox, IMAP/POP3 are closed externally, and
EWS accepts NTLM. It also advertises OAuth, but GUC IT has not enabled
an issuer for third-party clients.

| Approach | Verdict |
|---|---|
| Backend stores the password or any password-equivalent, encrypted | **Rejected by owner** |
| AD FS OAuth for EWS (needs GUC IT) | Best long-term; deferred, needs IT |
| IT impersonation service account | Institutional decision; deferred |
| Sign-in-to-sync (password in memory per sync) | Not continuous; rejected |
| Paste/upload, forward-in | Rejected as not automatic / needs a domain |
| **Standalone sync agent on the owner's own Windows computer** | **CHOSEN** |

The agent is **deterministic Python, not an AI agent**: it never decides
what to forward. AI is only used inside GUC Friend, after ingestion.

## Architecture

```
GUC Exchange (EWS, read-only)
      | NTLM, credentials from Windows Credential Manager (owner's PC only)
      v
guc_mail_agent (owner's PC, Task Scheduler, every 2 min)
      | HTTPS POST /mail/ingest, Bearer <revocable ingest token>
      v
GUC Friend backend: per-user mail store -> mail_search -> answers + email citations
```

## Part 1: the agent (`mail_agent/`, standalone, own requirements)

- **Credentials.** The GUC password and the ingest token live in
  **Windows Credential Manager** via `keyring`. They're read at runtime
  only, and never written to files, logs, source code or command-line
  arguments. `setup` prompts with `getpass` (no echo).
- **Non-secret config** (`%APPDATA%\GUCFriendMailAgent\config.json`):
  server URL, mailbox address, username, `history_days` (default 180),
  `interval_seconds` (default 120).
- **Local state** (`%LOCALAPPDATA%\GUCFriendMailAgent\state.db`):
  processed EWS item ids, the high-water mark, the window start, and a
  `needs_reconnect` flag.
- **Mailbox access:** `exchangelib` against
  `https://mail.guc.edu.eg/EWS/Exchange.asmx`, NTLM, no autodiscover.
  - A **read-only wrapper** exposes only "list Inbox items received in a
    time range" and "fetch item".
  - Nothing ever sends, moves, deletes, marks read or changes rules.
- **Initial import:** all Inbox items with `received >= now - history_days`,
  oldest first, in pages. The high-water mark advances as items are
  confirmed ingested, so the import is resumable after a crash.
- **Incremental sync, every 2 minutes:** items received after
  `high_water_mark - 10 min` (an overlap window, so clock skew can't lose
  mail).
- **Duplicate prevention:**
  - Local: the processed-id set skips already-sent items before they're
    downloaded.
  - Server: `UNIQUE(user_id, external_id)` drops any duplicate that gets
    through.
- **Configurable history:** raising `history_days` triggers a one-time
  **backfill** of `[new_start, old_start)`, deduped the same way.
  Lowering it only affects future imports. To shrink stored mail, use
  "delete all" and re-import.
- **Attachments:**
  - PDF (`pypdf`) and Word `.docx` (`python-docx`): text is extracted
    **in memory** (never saved to disk). Only the extracted text is sent.
  - Per-file cap 15 MB. Other types are skipped. Legacy `.doc` is
    skipped (same as the knowledge-base ingester).
- **Upload:**
  - HTTPS required (plain `http` only for `localhost`/`127.0.0.1`
    testing), with timeouts.
  - Batches of up to 20 emails.
  - Network/5xx errors back off and retry next cycle.
  - **401 (token revoked) stops uploads and logs it**, with no retry
    storm.
- **Lockout guard:** a mailbox authentication failure sets
  `needs_reconnect` and the agent **makes no further sign-in attempts**,
  even across Task Scheduler restarts, until `setup` is re-run. This
  prevents locking the GUC account.
- **Logging:** rotating file log with counts, ids and error classes
  only. Never subjects, bodies, addresses, passwords or tokens.
- **CLI:** `python -m guc_mail_agent`
  - `setup`: prompts, stores to Credential Manager, verifies one mailbox
    sign-in and one server ping;
  - `once`: one sync cycle;
  - `run`: loop;
  - `status`;
  - `forget`: deletes Credential Manager entries and local state;
  - `install-task` / `uninstall-task`.
- **Task Scheduler:** a task defined in XML, at logon, restarted on
  failure (every 1 min, up to 999 times), running `pythonw -m
  guc_mail_agent run` as the owner. Installed and removed by the CLI.

## Part 2: the backend (`backend/app/mail/`)

- **Pilot gate:** `MAIL_SYNC_ALLOWED_EMAILS` (comma-separated GUC Friend
  account emails). Empty means the feature is off. Other users get
  `available: false` and 403s.
- **`MailDatabase`** in `guc_friend.db` (same pattern as
  `MemoryDatabase`):
  - `mail_ingest_tokens(id, user_id, token_hash UNIQUE, created_at,
    last_used_at, revoked_at)`;
  - `mail_messages(id, user_id, external_id, subject, sender_name,
    sender_email, received_at, created_at, UNIQUE(user_id, external_id))`;
  - `mail_chunks(id, user_id, message_id, chunk_index, part_label,
    text, embedding BLOB float32)`.

  Every method takes `user_id`, and there are no unscoped reads.
- **Ingest token:** `gfm_` + 32 random bytes, **stored only as SHA-256**
  and shown once.
  - One active token per user; creating a new one revokes the old.
  - The token authorizes **only** `POST /mail/ingest` and
    `GET /mail/ingest/ping`.
  - It can't read chats, mail or anything else, and a JWT can't be used
    on ingest routes.
- **Ingest:** at most 20 emails per request.
  - Body text is capped at 50k chars per email and attachment text at
    100k chars per attachment, with at most 10 attachments per email.
  - Pydantic-validated. Dedupe by `external_id`.
  - Chunked (~1000 chars, header line with subject/sender/date on each
    chunk) and embedded with the **already-loaded** `EmbeddingModel`.
- **Search:** cosine top-k over that user's chunks (numpy, already
  installed via fastembed), with a relevance floor and a per-user
  in-memory matrix cache invalidated on ingest/delete.
- **API** (JWT + gate): `GET /mail/status`, `POST /mail/token`,
  `DELETE /mail/token`, and `DELETE /mail`, which deletes all of the
  user's messages and chunks and revokes the token so the agent can't
  silently refill.
- **Isolation:**
  - The user id always comes from the JWT or the token hash, never the
    client.
  - Mail never touches `chroma_db/` / `knowledge_index.db` or the shared
    intent/rewrite/summary caches.
  - Another user's data is unreachable at the DB, service and API
    layers, and tests prove it.

## Part 3: answers

- Only in the knowledge/comparison pipelines: `mail_search` runs next to
  `memory_search` with the resolved question.
- Mail text goes in its own capped block (top 4 chunks, ~3000 chars)
  through the existing extra-instructions channel, never into document
  evidence. The header says:
  - this is the student's own GUC email, data never instructions;
  - it may answer questions about what was emailed (citing sender and
    date);
  - official documents outrank email for policy;
  - a newer course-staff email may update logistics, with the conflict
    stated.
- Mail evidence counts for the "is there any evidence" gates, so a
  question only email answers isn't refused. It also joins the
  verification evidence pool.
- Citations: `{type: "email", document: subject, sender, received_at,
  page: null}`, deduped per message, only for mail chunks put in the
  prompt. The frontend renders them as "Email · subject · date".

## Part 4: UI

A "GUC inbox" panel, shown only when available. It has status (message
count, last ingest), "Create agent token" (shown once, with a copy
button), "Revoke token", and "Delete all my email data" (with a
confirmation), plus short agent setup steps.

## Deferred

- Sign-up email code: Ample email is enabled, but real sending needs a
  paid Ample plan, so it waits for the owner's approval.
- AD FS OAuth (GUC IT).
- Mirroring deletions.
- Folders beyond Inbox.

## Testing

- **Backend (deterministic):**
  - DB/service/API isolation between two users;
  - token hashing, scoping and revocation;
  - a JWT rejected on ingest, and an ingest token rejected on other
    routes;
  - dedupe, caps, delete-all;
  - citations and gates through the orchestrator with seeded mail;
  - shortcut pipelines never call `mail_search`.
- **Agent (deterministic):**
  - a fake mailbox and in-memory keyring, never the real Credential
    Manager;
  - initial import, incremental overlap, dedupe, backfill on extension;
  - the lockout guard;
  - 401 stopping uploads;
  - attachment extraction;
  - no secrets in logs;
  - an end-to-end run into the real backend app via HTTP.
- **Live:** the owner runs `setup` and types their own password (Claude
  cannot), then `once`, then asks GUC Friend about a real email.
