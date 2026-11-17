"""
Ingest tokens for the personal mail sync agent.

A token is high-entropy random data (32 bytes), so a plain SHA-256
digest is a safe at-rest form: there is nothing to brute-force, and the
plaintext is shown to the user exactly once and never stored.
"""

import hashlib
import secrets

TOKEN_PREFIX = "gfm_"


def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
