# GUC Friend mail sync agent

A small program that runs on **your own Windows computer**. It reads your
GUC Inbox and sends the text of your emails (plus the text of PDF and Word
attachments) to GUC Friend, so GUC Friend can answer questions about them.

- **Your GUC password never reaches GUC Friend.** It's stored in Windows
  Credential Manager on this computer and is only sent to GUC's own mail
  server (`mail.guc.edu.eg`).
- **Read-only.** The agent can list and read Inbox emails. It cannot send,
  delete, move, or mark anything.
- **Deterministic.** No AI decides what to send: every Inbox email in your
  chosen history window is sent once, in order. GUC Friend's AI only reads
  the emails after they arrive.
- **Revocable.** The agent authenticates to GUC Friend with an agent token
  you create in the GUC inbox panel. Revoking it (or "Delete all my email
  data") stops the agent instantly.

## Why it works this way

GUC hosts student mail on its own Exchange Server 2019. IMAP and POP3 are
closed from outside campus, and there's no Microsoft 365 mailbox, so there
is no "Sign in with Microsoft" option. The only way in is Exchange Web
Services (EWS) with your username and password. Running the agent on your
own computer keeps that password off GUC Friend's servers.

## Setup (once)

Requires Python 3.12 on Windows.

1. In GUC Friend, open **Inbox** in the header and click **Create agent
   token**. Keep the page open; the token is shown only once.
2. In a terminal, from this `mail_agent` folder:

   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   .venv\Scripts\python -m guc_mail_agent setup
   ```

   `setup` asks for the GUC Friend address, your GUC email, your username
   (usually the same as the email), how many days of past email to import
   (default 180), your GUC password and the agent token. Neither secret is
   echoed. It checks the token with GUC Friend, then signs in to GUC
   **exactly once**. If GUC rejects the password, nothing is saved.

3. Sync now, then keep it running automatically:

   ```powershell
   .venv\Scripts\python -m guc_mail_agent once
   .venv\Scripts\python -m guc_mail_agent install-task
   ```

   `install-task` adds a Windows Task Scheduler task that starts at logon,
   syncs every 2 minutes, and restarts if it ever stops. The computer has
   to be on and online for new mail to sync.

## Everyday commands

| Command | What it does |
|---|---|
| `status` | Last sync, emails uploaded, whether secrets are stored (never shows them) |
| `once` | One sync cycle now |
| `setup` | Re-run after changing your GUC password, or with a new agent token |
| `forget` | Deletes the stored password, token, settings and local sync state from this computer |
| `uninstall-task` | Removes the Task Scheduler task |

Run each as `.venv\Scripts\python -m guc_mail_agent <command>`.

## Importing more history

Run `setup` again and enter a bigger number of days (up to 3650). The next
cycle backfills only the older range; emails already sent are never sent
again.

## Safety behaviour

- **Lockout guard.** If GUC ever rejects the saved password (for example,
  you changed it), the agent stops signing in completely, even across
  restarts, until you run `setup` again. It never retries a rejected
  password, so it can't lock your GUC account.
- **Revoked token.** If GUC Friend rejects the token, uploads stop until
  `setup` is run with a new token.
- **Logs** (`%LOCALAPPDATA%\GUCFriendMailAgent\agent.log`) contain counts
  and statuses only. Never subjects, bodies, addresses or secrets.
- **Attachments** are read in memory and never saved to disk. Only PDF and
  `.docx` are read (max 15 MB each). Everything else is skipped.

## Removing everything

1. In GUC Friend: **Inbox → Delete all my email data**. This deletes every
   synced email and revokes the token.
2. On this computer: `uninstall-task`, then `forget`.

## Development

```powershell
.venv\Scripts\python -m pytest tests            # agent tests (no network, fake keyring)
..\.venv\Scripts\python -m pytest tests\test_end_to_end.py   # agent -> real backend app (backend venv)
```

Tests never touch the real Credential Manager, the GUC server or your
`%APPDATA%`.
