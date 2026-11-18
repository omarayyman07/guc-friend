"""
Non-secret settings, stored as JSON in %APPDATA%\\GUCFriendMailAgent\\config.json.

Secrets never go here: the GUC password and the ingest token live only
in Windows Credential Manager (see credentials.py).
"""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

APP_DIR_NAME = "GUCFriendMailAgent"
MIN_INTERVAL_SECONDS = 30
MAX_HISTORY_DAYS = 3650
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ConfigError(ValueError):
    pass


def _home_override() -> Path | None:
    value = os.environ.get("GUC_MAIL_AGENT_HOME")
    return Path(value) if value else None


def config_dir() -> Path:
    override = _home_override()
    base = override / "config" if override else Path(os.environ.get("APPDATA", Path.home())) / APP_DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def state_dir() -> Path:
    override = _home_override()
    base = override / "state" if override else Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_path() -> Path:
    return config_dir() / "config.json"


@dataclass
class AgentConfig:
    server_url: str
    mailbox_email: str
    username: str
    history_days: int = 180
    interval_seconds: int = 120
    ews_server: str = "mail.guc.edu.eg"

    def validate(self) -> "AgentConfig":

        parsed = urlparse(self.server_url)

        if parsed.scheme == "http" and parsed.hostname not in _LOCAL_HOSTS:
            raise ConfigError("server_url must use https:// (plain http is only allowed for localhost testing).")

        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ConfigError("server_url must be a full URL such as https://example.ample.run")

        if "@" not in self.mailbox_email:
            raise ConfigError("mailbox_email must be your GUC email address.")

        if not self.username:
            raise ConfigError("username is required.")

        if not 1 <= int(self.history_days) <= MAX_HISTORY_DAYS:
            raise ConfigError(f"history_days must be between 1 and {MAX_HISTORY_DAYS}.")

        if int(self.interval_seconds) < MIN_INTERVAL_SECONDS:
            raise ConfigError(f"interval_seconds must be at least {MIN_INTERVAL_SECONDS}.")

        return self

    @property
    def base_url(self) -> str:
        return self.server_url.rstrip("/")

    def save(self, path: Path | None = None) -> None:
        self.validate()
        (path or config_path()).write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | None = None) -> "AgentConfig":
        target = path or config_path()

        if not target.exists():
            raise ConfigError("Not set up yet. Run: python -m guc_mail_agent setup")

        return cls(**json.loads(target.read_text(encoding="utf-8"))).validate()


def relay_config_path() -> Path:
    return config_dir() / "relay.json"


@dataclass
class RelayConfig:
    """Settings for the import relay (see relay.py). The relay token itself is in Credential Manager; only its hash is here."""

    server_url: str
    token_sha256: str
    ews_server: str = "mail.guc.edu.eg"

    def validate(self) -> "RelayConfig":

        parsed = urlparse(self.server_url)

        if parsed.scheme == "http" and parsed.hostname not in _LOCAL_HOSTS:
            raise ConfigError("server_url must use https:// (plain http is only allowed for localhost testing).")

        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ConfigError("server_url must be a full URL such as https://example.ample.run")

        return self

    @property
    def base_url(self) -> str:
        return self.server_url.rstrip("/")

    def save(self, path: Path | None = None) -> None:
        self.validate()
        (path or relay_config_path()).write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | None = None) -> "RelayConfig":
        target = path or relay_config_path()

        if not target.exists():
            raise ConfigError("Relay not set up yet. Run: python -m guc_mail_agent relay-setup")

        return cls(**json.loads(target.read_text(encoding="utf-8"))).validate()
