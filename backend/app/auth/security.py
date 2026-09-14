"""
Password hashing (bcrypt directly) and JWT encode/decode (PyJWT
directly). No passlib -- it has known compatibility problems with
newer bcrypt releases; bcrypt's own two-function API is small enough
not to need a wrapper library.
"""

import time

import bcrypt
import jwt

from ..config import JWT_ALGORITHM, JWT_EXPIRE_MINUTES, JWT_SECRET_KEY


def hash_password(password: str) -> str:

    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:

    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        # Malformed/corrupt hash -- never let that surface as a 500.
        return False


def create_access_token(user_id: str, email: str, role: str) -> str:

    now = int(time.time())

    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "iat": now,
        "exp": now + JWT_EXPIRE_MINUTES * 60,
    }

    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


class TokenError(Exception):
    """Raised for any invalid/expired/malformed token -- callers map this to a 401, never a 500."""


def decode_access_token(token: str) -> dict:

    try:
        return jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError as error:
        raise TokenError(str(error))
