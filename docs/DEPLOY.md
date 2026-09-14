# GUC Friend — Deployment Runbook

_Written for: whoever deploys this (today, that's you). Assumes no
prior deployment experience with this stack._

Target: **a free, invite-only public URL.**

---

## 1. What you're deploying, and why it constrains the choice

GUC Friend is **one stateful Python process**, not a static site:

| Piece | Needs |
|---|---|
| FastAPI + uvicorn | a long-lived process (not serverless) |
| `chroma_db/` (59 MB) | disk, read at startup |
| `knowledge_index.db` (9.7 MB) | disk |
| `guc_friend.db` | disk, **written** constantly (users, chats, memory) |
| `bge-small` embedding model | ~400–600 MB RAM once loaded |
| `InMemoryRateLimiter` | one process (counters are in RAM) |

This rules out Vercel, Netlify, Cloudflare Workers, and Cloud Run **for
the backend** — they're serverless, so there's no persistent disk and no
single long-lived process for the rate limiter.

The image in this repo takes the **single-service** approach: FastAPI
serves the built React app itself. One container, one URL, no CORS to
configure.

---

## 2. Recommended free host: Hugging Face Spaces (Docker)

Chosen because it is genuinely free with no credit card, gives **16 GB
RAM** (far more than the embedding model needs), and natively runs a
Dockerfile.

**The one real catch — read this before you rely on it:** the free tier's
disk is **ephemeral**. On a rebuild or a restart, anything written at
runtime is gone. Concretely:

- ✅ The **knowledge base survives** — `chroma_db/` and
  `knowledge_index.db` are baked into the image (see `Dockerfile`).
- ❌ **Accounts, chats and memories do not.** On restart, everyone must
  sign up again.

For an invite-only pilot that's often acceptable. If it isn't, see
§6 for the options.

Free Spaces also **sleep after ~48h of inactivity** and cold-start on the
next visit (slow first request while the model loads).

### Steps

1. Create a **free** account at huggingface.co.
2. **New Space** → SDK: **Docker** → template: **Blank** → visibility:
   **Public** (the *app* is still invite-gated; "Private" would stop your
   testers reaching it at all).
3. Push this repo to the Space:

```bash
git init                       # this project isn't a git repo yet
git add .
git commit -m "Deploy GUC Friend"
git remote add space https://huggingface.co/spaces/<you>/<space-name>
git push space main
```

`.dockerignore` already excludes `.env`, your local `guc_friend.db`,
`node_modules/`, and `.venv/`, so none of those are uploaded.

4. In the Space: **Settings → Variables and secrets**, add:

| Name | Kind | Value |
|---|---|---|
| `GROQ_API_KEY` | **Secret** | your Groq key |
| `JWT_SECRET_KEY` | **Secret** | a long random string (see below) |
| `REGISTRATION_INVITE_CODES` | Secret | e.g. `guc-pilot-2026` |
| `ENVIRONMENT` | Variable | `production` |

Generate a JWT secret:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

5. The Space builds and starts. First build takes several minutes
   (installing deps and building the frontend).

### Verify it (do this, don't assume)

```powershell
$base = "https://<you>-<space-name>.hf.space"

# 1. The app itself loads (HTML, not JSON)
(Invoke-WebRequest "$base/" -UseBasicParsing).StatusCode

# 2. Dependencies are actually up
Invoke-RestMethod "$base/ready"
#    expect: database ok, embedding_model ok, groq_api_key configured

# 3. The invite gate is ON
(Invoke-RestMethod "$base/health").invite_required   # must be True

# 4. Registration without a code is refused
$body = @{ email="probe@test.com"; password="correct-horse-battery" } | ConvertTo-Json
Invoke-RestMethod "$base/auth/register" -Method Post -ContentType "application/json" -Body $body
#    expect: HTTP 400
```

If step 3 prints `False`, `REGISTRATION_INVITE_CODES` didn't reach the
container — **fix that before sharing the link.**

---

## 3. Required environment variables

| Variable | Why it matters |
|---|---|
| `GROQ_API_KEY` | Without it `/ready` returns 503 and no answers generate. |
| `JWT_SECRET_KEY` | **Unset = randomly generated per restart**, which silently logs every user out on each redeploy. |
| `REGISTRATION_INVITE_CODES` | Comma-separated allowlist. **Empty = anyone can register.** |
| `ENVIRONMENT` | `production`. |
| `CORS_ALLOWED_ORIGINS` | Only needed if the frontend is on a *different* domain than the API. Not needed for the single-service image. |

Already set by the `Dockerfile` — don't override unless you know why:
`FRONTEND_DIST`, `VECTOR_DB_DIR`, `KNOWLEDGE_INDEX_PATH`, `DATABASE_PATH`.

---

## 4. Invite-only registration

Registration is open when `REGISTRATION_INVITE_CODES` is empty (so local
dev and the test suite are unaffected) and gated the moment you set it.

- Multiple codes: `REGISTRATION_INVITE_CODES=class-a,class-b` — useful
  for telling cohorts apart.
- Rotating a code: change the variable and restart. Existing accounts
  keep working; the code is only checked at sign-up.
- `GET /health` returns `invite_required: true/false` so the sign-up form
  shows the field only when needed. It **never** returns the codes.

---

## 5. Before you share the link

- [ ] `/ready` is fully green.
- [ ] `/health` reports `invite_required: true`.
- [ ] Registration without a code returns 400.
- [ ] `JWT_SECRET_KEY` is set (otherwise every redeploy logs everyone out).
- [ ] **Register your own account first** — the first account ever created
      claims any pre-existing unowned chats (`claim_orphaned_chats`). With
      a fresh database there are none, but registering first also makes
      you the natural owner.
- [ ] You accept the Groq quota risk in §7.

---

## 6. If losing accounts on restart isn't acceptable

In rough order of effort:

1. **HF Spaces persistent storage** — $5/mo. Solves it outright. Not free.
2. **Oracle Cloud Always Free VM** — a genuinely free, always-on VM with a
   real disk (credit card required for identity verification only). Real
   persistence, but you set up nginx, TLS, and systemd yourself.
3. **Periodically copy `guc_friend.db` to a private HF Dataset repo** —
   free, but it's a backup/restore cycle you'd have to build, and writes
   between snapshots are still lost.

Also note `docs/LAUNCH.md` lists **backups/DR as a CRITICAL gap**: there
is no automated backup of `guc_friend.db` or `chroma_db` today. Ephemeral
hosting makes that worse, not better.

---

## 7. Cost and quota reality

Hosting is free. **Groq is the real limit.** Every user shares your single
API key and its daily token quota — a quota you already hit repeatedly
during solo development. With even a handful of active testers, expect to
exhaust it, after which answers fail until the quota resets.

Watch usage with:

```
GET /admin/metrics       (requires an admin account)
python manage.py metrics
```

Note: token counts are **not** captured (`LLMProvider` discards
`response.usage`) — you get request/latency/pipeline counts, not tokens.
This is a known gap, honestly reported rather than estimated.

---

## 8. Updating a deployed instance

```bash
git add .
git commit -m "..."
git push space main
```

The Space rebuilds automatically. On the free tier this **wipes accounts
and chats** (§2). The knowledge base is rebuilt from the image, so it
survives.

To add GUC documents, ingest locally, then redeploy so the updated
`chroma_db/` is baked into the new image:

```powershell
cd backend
python manage.py ingest ..\knowledge\<file>
python manage.py check       # confirm no orphaned vector entries
```

Per `CLAUDE.md` §22, always restart the backend after ingesting.

---

## 9. Known limitations of this deployment

- **Free-tier data loss on restart** (§2) — the big one.
- **Single process**: `InMemoryRateLimiter` counters and SQLite both
  assume one process. Don't scale to multiple replicas without replacing
  the limiter (the `RateLimiter` interface exists for exactly this).
- **No load testing has ever been done** (`docs/LAUNCH.md`).
- **No CI/CD** — deploys are a manual push.
- **Cold starts** after the Space sleeps: the first request waits for the
  embedding model to load.
- **Corpus is 6 documents** (`docs/COVERAGE.md`) — the assistant will
  honestly decline most real GUC questions. This is the single biggest
  limiter on how useful the deployed app feels, and it's a data task, not
  a code one.
