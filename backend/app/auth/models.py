"""
Auth request/response/internal types. UserPublic is what ever leaves
this process (API responses, dependency injection into routes) --
it never includes password_hash. User (internal) is what the database
layer and AuthService pass around, and is not a FastAPI response model
anywhere.
"""

from pydantic import BaseModel, Field, field_validator


class User(BaseModel):
    """Internal representation -- includes the password hash. Never returned from an API route."""

    id: str
    email: str
    password_hash: str
    role: str = "user"
    created_at: str
    updated_at: str


class UserPublic(BaseModel):
    """Safe-to-return user shape -- no password_hash, ever."""

    id: str
    email: str
    role: str
    created_at: str


def _normalize_email(value: str) -> str:
    """
    A lightweight shape check, not full RFC 5322 validation --
    `email-validator` isn't a dependency this project otherwise needs
    (see JWT/bcrypt-only in requirements.txt), and "looks like an
    email, reasonable length, one @" is enough to keep this a sane
    identifier without adding a new package for it.
    """

    value = value.strip().lower()

    if not value or "@" not in value or value.startswith("@") or value.endswith("@"):
        raise ValueError("Enter a valid email address.")

    if len(value) > 254:
        raise ValueError("Email address is too long.")

    return value


class RegisterRequest(BaseModel):

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    invite_code: str | None = Field(default=None, max_length=128)

    _normalize_email = field_validator("email")(_normalize_email)


class LoginRequest(BaseModel):

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    _normalize_email = field_validator("email")(_normalize_email)


class TokenResponse(BaseModel):

    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class TokenPayload(BaseModel):
    """Decoded JWT claims this app actually relies on."""

    sub: str
    email: str
    role: str
    exp: int
