"""
Agent logging: a rotating file in %LOCALAPPDATA%\\GUCFriendMailAgent\\agent.log
(plus the console for interactive commands).

The agent's own messages carry counts and statuses only. Third-party
libraries are held at WARNING: exchangelib's debug output includes raw
EWS XML (email content), which must never reach the log.
"""

import logging
from logging.handlers import RotatingFileHandler

from .config import state_dir


def configure(console: bool = True) -> None:

    root = logging.getLogger()
    root.setLevel(logging.INFO)

    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")

    file_handler = RotatingFileHandler(state_dir() / "agent.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        root.addHandler(console_handler)

    for noisy in ("exchangelib", "httpx", "httpcore", "requests_ntlm", "spnego", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
