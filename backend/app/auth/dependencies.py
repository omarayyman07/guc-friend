"""
FastAPI Depends() functions -- the JWT validation entry point for every
protected route. `app.main` builds one AuthService and overrides
`_auth_service_singleton` at import time; tests instead override
`get_current_user` directly via `app.dependency_overrides` (see
tests/conftest.py) so no real JWT ever needs to be minted in the test
suite.
"""

from fastapi import Depends, Header, HTTPException

from .models import UserPublic
from .security import TokenError, decode_access_token
from .service import AuthService

_auth_service_singleton: AuthService | None = None


def set_auth_service(service: AuthService) -> None:
    global _auth_service_singleton
    _auth_service_singleton = service


def get_auth_service() -> AuthService:

    if _auth_service_singleton is None:
        raise RuntimeError("AuthService has not been initialized.")

    return _auth_service_singleton


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    authorization: str | None = Header(default=None),
    auth_service: AuthService = Depends(get_auth_service),
) -> UserPublic:

    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized("Not authenticated.")

    token = authorization[len("bearer "):].strip()

    if not token:
        raise _unauthorized("Not authenticated.")

    try:
        payload = decode_access_token(token)
    except TokenError:
        raise _unauthorized("Invalid or expired token.")

    user = auth_service.get_user(payload.get("sub", ""))

    if user is None:
        raise _unauthorized("Invalid or expired token.")

    return user


def require_admin(current_user: UserPublic = Depends(get_current_user)) -> UserPublic:

    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required.")

    return current_user
