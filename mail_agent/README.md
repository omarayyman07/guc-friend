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

## Import relay (lets students import from the website)

GUC's mail server doesn't answer GUC Friend's hosting, which is outside
Egypt. The relay mode lets a computer **inside Egypt** do the signing in
for website imports. A student types their GUC email and password in
GUC Friend's Inbox panel. This computer picks up the request over HTTPS,
signs in to `mail.guc.edu.eg` once, imports the period they chose
(read-only), and then forgets the password. The password is never
saved: not on disk, not in Credential Manager, not in logs.

```powershell
.venv\Scripts\python -m guc_mail_agent relay-setup          # creates the relay token, prints its hash
.venv\Scripts\python -m guc_mail_agent relay-install-task   # run the relay at logon, restart on failure
```

`relay-setup` prints a line like `MAIL_RELAY_TOKEN_SHA256=...`. That's
a hash, not a secret; set it on the GUC Friend server. Website import
only works while this computer is on and online. When the relay is
offline, GUC Friend refuses to accept passwords and says the helper is
offline.

Run these commands in a normal PowerShell window. Some packaged desktop
apps redirect AppData for anything launched from inside them, and then
the task that starts at logon can't find the settings. If `relay` works
by hand but the task exits with code 2, that's the cause: re-run
`relay-setup` from a plain terminal.

To stop being a relay, run `relay-uninstall-task`. It removes the task,
the relay token and the relay settings.

## Development

```powershell
.venv\Scripts\python -m pytest tests            # agent tests (no network, fake keyring)
..\.venv\Scripts\python -m pytest tests\test_end_to_end.py   # agent -> real backend app (backend venv)
```

Tests never touch the real Credential Manager, the GUC server or your
`%APPDATA%`.
