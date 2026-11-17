"""
Test isolation for the agent: never touch the real Windows Credential
Manager or the real %APPDATA% folders.

`keyring` is optional here only so test_end_to_end.py can run under the
backend's venv (which doesn't have it); the agent's own venv always has it.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import keyring
    from keyring.backend import KeyringBackend
except ImportError:  # backend venv running the end-to-end test
    keyring = None
    KeyringBackend = object


class MemoryKeyring(KeyringBackend):
    """In-memory stand-in for Windows Credential Manager."""

    priority = 1
    is_test_backend = True

    def __init__(self):
        super().__init__()
        self.store = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("GUC_MAIL_AGENT_HOME", str(tmp_path / "agent-home"))

    if keyring is None:
        yield None
        return

    backend = MemoryKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)
