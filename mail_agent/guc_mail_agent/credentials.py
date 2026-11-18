"""
Secrets, via `keyring` -> Windows Credential Manager (encrypted to the
Windows login). Read at runtime only; never written to files, logs,
command-line arguments or source code, and never sent anywhere except:
the GUC password to GUC's own mail server, the ingest token to GUC Friend.
"""

import keyring

SERVICE_NAME = "GUC Friend Mail Agent"
_TOKEN_KEY = "ingest-token"
_RELAY_TOKEN_KEY = "relay-token"


class InsecureKeyringError(RuntimeError):
    pass


def _password_key(username: str) -> str:
    return f"guc-password:{username}"


def assert_secure_backend() -> None:
    """Refuse to store secrets anywhere but a real OS credential store (or the test stand-in)."""

    backend = keyring.get_keyring()

    if getattr(backend, "is_test_backend", False):
        return

    module = type(backend).__module__
    name = type(backend).__name__

    if module.startswith("keyring.backends.Windows") or name == "WinVaultKeyring":
        return

    raise InsecureKeyringError(
        f"No secure credential store available (found {module}.{name}). "
        "This agent only stores secrets in Windows Credential Manager."
    )


def set_password(username: str, password: str) -> None:
    keyring.set_password(SERVICE_NAME, _password_key(username), password)


def get_password(username: str) -> str | None:
    return keyring.get_password(SERVICE_NAME, _password_key(username))


def set_ingest_token(token: str) -> None:
    keyring.set_password(SERVICE_NAME, _TOKEN_KEY, token)


def get_ingest_token() -> str | None:
    return keyring.get_password(SERVICE_NAME, _TOKEN_KEY)


def set_relay_token(token: str) -> None:
    keyring.set_password(SERVICE_NAME, _RELAY_TOKEN_KEY, token)


def get_relay_token() -> str | None:
    return keyring.get_password(SERVICE_NAME, _RELAY_TOKEN_KEY)


def forget_relay() -> None:
    try:
        keyring.delete_password(SERVICE_NAME, _RELAY_TOKEN_KEY)
    except keyring.errors.PasswordDeleteError:
        pass


def forget(username: str) -> None:
    for key in (_password_key(username), _TOKEN_KEY):
        try:
            keyring.delete_password(SERVICE_NAME, key)
        except keyring.errors.PasswordDeleteError:
            pass
