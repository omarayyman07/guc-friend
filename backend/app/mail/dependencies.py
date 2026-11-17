"""
Authentication for the mail sync agent's two routes.

The agent presents its ingest token (`Authorization: Bearer gfm_...`),
never a JWT. A token only ever resolves to the user it was issued to and
only these routes accept it -- it cannot read chats, mail, memory or
anything else, and a JWT is rejected here. That keeps a stolen agent
token to "can add email to one account", never "can read it".
"""

from fastapi import Depends, HTTPException, Request

from ..core.rate_limit import RateLimiter, _TIER_LIMITS, get_rate_limiter
from .tokens import TOKEN_PREFIX

_mail_service = None


def set_mail_service(service) -> None:
    global _mail_service
    _mail_service = service


def get_ingest_user(request: Request, limiter: RateLimiter = Depends(get_rate_limiter)) -> str:

    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")

    if scheme.lower() != "bearer" or not token.startswith(TOKEN_PREFIX) or _mail_service is None:
        raise HTTPException(status_code=401, detail="A valid mail agent token is required.")

    user_id = _mail_service.database.resolve_token(token.strip())

    if user_id is None:
        raise HTTPException(status_code=401, detail="This mail agent token is invalid or was revoked.")

    if not limiter.check_and_increment("mail_ingest", user_id, _TIER_LIMITS["mail_ingest"]):
        raise HTTPException(status_code=429, detail="Too many uploads. Please try again shortly.")

    return user_id
