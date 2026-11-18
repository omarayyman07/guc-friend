"""
Command line for the GUC Friend mail sync agent.

    python -m guc_mail_agent setup           one-time: connect GUC mailbox + GUC Friend token
    python -m guc_mail_agent once            run one sync cycle now
    python -m guc_mail_agent run             keep syncing (what Task Scheduler runs)
    python -m guc_mail_agent status          show sync status (no secrets)
    python -m guc_mail_agent forget          delete stored secrets, settings and state
    python -m guc_mail_agent install-task    start automatically at logon, restart on failure
    python -m guc_mail_agent uninstall-task

  Import relay (website import -- see relay.py):
    python -m guc_mail_agent relay-setup           one-time: create the relay token
    python -m guc_mail_agent relay                 serve website import requests
    python -m guc_mail_agent relay-install-task    run the relay at logon, restart on failure
    python -m guc_mail_agent relay-uninstall-task
"""

import argparse
import logging
import hashlib
import secrets
import getpass
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import credentials, scheduler
from .config import AgentConfig, ConfigError, RelayConfig, config_path, relay_config_path, state_dir
from .logging_setup import configure
from .mailbox import EwsMailbox, MailboxAuthError, MailboxError
from .relay import RelayClient, RelayWorker
from .state import StateStore
from .sync import SyncEngine
from .uploader import NotAllowed, TokenRevoked, UploadError, Uploader

DEFAULT_SERVER = "https://7wayntax4twg.ample.run"


def _state() -> StateStore:
    return StateStore(state_dir() / "state.db")


def _ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value or (default or "")


def cmd_setup() -> int:

    credentials.assert_secure_backend()

    print("GUC Friend mail sync agent setup")
    print("Your GUC password is stored only in Windows Credential Manager on this computer.")
    print("It is sent only to GUC's own mail server (mail.guc.edu.eg), never to GUC Friend.\n")

    server_url = _ask("GUC Friend address", DEFAULT_SERVER)
    mailbox_email = _ask("Your GUC email address")
    username = _ask("GUC username (Enter = same as email)", mailbox_email)
    history = _ask("How many days of past email to import", "180")

    try:
        config = AgentConfig(server_url, mailbox_email, username, history_days=int(history)).validate()
    except (ConfigError, ValueError) as error:
        print(f"Setup stopped: {error}")
        return 2

    password = getpass.getpass("GUC password (not shown): ")
    token = getpass.getpass("GUC Friend agent token (from the GUC inbox panel, not shown): ").strip()

    try:
        Uploader(config.base_url, token).ping()
    except TokenRevoked:
        print("GUC Friend rejected that token. Create a new one in the GUC inbox panel and try again.")
        return 3
    except NotAllowed:
        print("GUC inbox sync isn't enabled for your GUC Friend account.")
        return 3
    except UploadError as error:
        print(f"Couldn't reach GUC Friend ({error}). Check the address and your connection.")
        return 3

    # Exactly one sign-in attempt; nothing is stored if GUC rejects it.
    try:
        now = datetime.now(timezone.utc)
        EwsMailbox(config.mailbox_email, config.username, password, config.ews_server).list_ids(
            now - timedelta(minutes=1), now
        )
    except MailboxAuthError:
        print("GUC rejected that username or password. Nothing was saved. (Not retrying, to avoid a lockout.)")
        return 4
    except MailboxError as error:
        print(f"Couldn't reach the GUC mail server ({error}). Nothing was saved; try again later.")
        return 4

    credentials.set_password(config.username, password)
    credentials.set_ingest_token(token)
    config.save()

    state = _state()
    state.set_needs_reconnect(False)
    state.set_token_revoked(False)

    print("\nConnected. Run 'python -m guc_mail_agent once' to sync now,")
    print("and 'python -m guc_mail_agent install-task' to keep syncing automatically.")
    return 0


def _build_engine() -> SyncEngine | None:

    config = AgentConfig.load()
    password = credentials.get_password(config.username)
    token = credentials.get_ingest_token()

    if not password or not token:
        print("Not set up (no stored credentials). Run: python -m guc_mail_agent setup")
        return None

    def mailbox_factory():
        return EwsMailbox(config.mailbox_email, config.username, password, config.ews_server)

    return SyncEngine(config, _state(), mailbox_factory, Uploader(config.base_url, token))


def cmd_once() -> int:
    engine = _build_engine()
    if engine is None:
        return 2
    result = engine.run_once()
    print(result)
    return 0 if result["status"] in {"ok", "partial"} else 1


def cmd_run() -> int:
    """Long-running loop. Re-reads settings and secrets every cycle, so a re-run of setup takes effect without a restart."""

    while True:
        interval = 120
        try:
            engine = _build_engine()
            if engine is not None:
                interval = engine.config.interval_seconds
                engine.run_once()
        except ConfigError:
            pass
        time.sleep(interval)


def cmd_status() -> int:
    try:
        config = AgentConfig.load()
    except ConfigError as error:
        print(error)
        return 2

    state = _state()
    print(f"GUC Friend:        {config.base_url}")
    print(f"Mailbox:           {config.mailbox_email}")
    print(f"History window:    {config.history_days} days")
    print(f"Sync interval:     {config.interval_seconds} s")
    print(f"Password stored:   {'yes' if credentials.get_password(config.username) else 'no'}")
    print(f"Token stored:      {'yes' if credentials.get_ingest_token() else 'no'}")
    print(f"Emails uploaded:   {state.processed_count()}")
    print(f"Last sync:         {state.last_sync() or 'never'}")
    if state.needs_reconnect():
        print("STOPPED: GUC rejected the saved password. Run setup again.")
    if state.token_revoked():
        print("STOPPED: GUC Friend revoked the token. Create a new one and run setup again.")
    return 0


def cmd_forget() -> int:
    try:
        username = AgentConfig.load().username
    except ConfigError:
        username = None

    if username:
        credentials.forget(username)

    for path in (config_path(), state_dir() / "state.db"):
        if path.exists():
            path.unlink()

    print("Removed stored password, token, settings and sync state from this computer.")
    print("Your already-synced email stays in GUC Friend until you delete it there (GUC inbox panel).")
    return 0


def cmd_install_task() -> int:
    working_dir = str(Path(__file__).resolve().parents[1])
    scheduler.install(sys.executable, working_dir)
    print(f"Installed Task Scheduler task '{scheduler.TASK_NAME}' (starts at logon, restarts on failure).")
    return 0


def cmd_uninstall_task() -> int:
    scheduler.uninstall()
    print(f"Removed Task Scheduler task '{scheduler.TASK_NAME}'.")
    return 0


def cmd_relay_setup() -> int:
    """Creates the relay's token (kept in Credential Manager) and prints the hash GUC Friend needs."""

    credentials.assert_secure_backend()

    print("GUC Friend import relay setup")
    print("This computer will sign in to GUC mail on behalf of students who import from the website.")
    print("Their passwords are only held in memory during an import, never saved.\n")

    server_url = _ask("GUC Friend address", DEFAULT_SERVER)
    token = "gfr_" + secrets.token_urlsafe(32)
    token_sha256 = hashlib.sha256(token.encode("utf-8")).hexdigest()

    try:
        config = RelayConfig(server_url, token_sha256).validate()
    except ConfigError as error:
        print(f"Setup stopped: {error}")
        return 2

    credentials.set_relay_token(token)
    config.save()

    print("\nRelay token created and stored in Windows Credential Manager.")
    print("Set this on the GUC Friend server (it's a hash, not a secret):\n")
    print(f"    MAIL_RELAY_TOKEN_SHA256={token_sha256}\n")
    print("Then run 'python -m guc_mail_agent relay' (or relay-install-task to run it at logon).")
    return 0


def cmd_relay() -> int:
    # Under Task Scheduler (pythonw) there is no console, so reasons for stopping go to the log too.
    log = logging.getLogger("guc_mail_agent.relay")

    try:
        config = RelayConfig.load()
    except ConfigError as error:
        log.error("relay_not_started reason=config error=%s", error)
        print(error)
        return 2

    token = credentials.get_relay_token()

    if not token:
        log.error("relay_not_started reason=no_relay_token_in_credential_manager")
        print("No relay token stored. Run: python -m guc_mail_agent relay-setup")
        return 2

    print(f"Relay running for {config.base_url}. Press Ctrl+C to stop.")
    RelayWorker(RelayClient(config.base_url, token), ews_server=config.ews_server).serve_forever()
    return 0


def cmd_relay_install_task() -> int:
    working_dir = str(Path(__file__).resolve().parents[1])
    scheduler.install(
        sys.executable, working_dir, task_name=scheduler.RELAY_TASK_NAME, command_name="relay",
        description=scheduler.RELAY_DESCRIPTION,
    )
    print(f"Installed Task Scheduler task '{scheduler.RELAY_TASK_NAME}' (starts at logon, restarts on failure).")
    return 0


def cmd_relay_uninstall_task() -> int:
    scheduler.uninstall(scheduler.RELAY_TASK_NAME)
    credentials.forget_relay()
    if relay_config_path().exists():
        relay_config_path().unlink()
    print(f"Removed '{scheduler.RELAY_TASK_NAME}', the relay token and relay settings from this computer.")
    return 0


COMMANDS = {
    "setup": cmd_setup,
    "once": cmd_once,
    "run": cmd_run,
    "status": cmd_status,
    "forget": cmd_forget,
    "install-task": cmd_install_task,
    "uninstall-task": cmd_uninstall_task,
    "relay-setup": cmd_relay_setup,
    "relay": cmd_relay,
    "relay-install-task": cmd_relay_install_task,
    "relay-uninstall-task": cmd_relay_uninstall_task,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="guc_mail_agent", description="GUC Friend mail sync agent")
    parser.add_argument("command", choices=sorted(COMMANDS))
    args = parser.parse_args(argv)
    configure(console=args.command != "run" and sys.stderr is not None)
    return COMMANDS[args.command]()
