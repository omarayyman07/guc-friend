"""
Request-ID middleware + a consistent error envelope for every response.

RequestIDMiddleware is the single place a request_id is created (or
carried forward from an incoming X-Request-ID header) -- routes read it
off `request.state.request_id` instead of each minting their own
uuid4(), and every response (success or error) carries `X-Request-ID`.
The same middleware makes the one analytics write per request, after
`call_next()` returns -- by that point FastAPI's own exception handlers
(registered below) have already turned any error into a normal
Response, so this is a single, uniform write path regardless of outcome.
"""

import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from ..observability.logging import get_logger

logger = get_logger("api")


def _error_category(status_code: int) -> str | None:

    if status_code >= 500:
        return "server_error"
    if status_code == 429:
        return "rate_limited"
    if status_code in (401, 403):
        return "auth_error"
    if status_code == 404:
        return "not_found"
    if status_code in (400, 422):
        return "validation_error"

    return None


def _error_body(status_code: int, message: str, request_id: str) -> dict:

    return {"error": {"code": status_code, "message": message, "request_id": request_id}}


class RequestIDMiddleware(BaseHTTPMiddleware):

    def __init__(self, app, analytics_database=None):
        super().__init__(app)
        self.analytics_database = analytics_database

    async def dispatch(self, request: Request, call_next):

        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        request.state.analytics_extra = {}

        start = time.monotonic()

        try:
            response = await call_next(request)
        except Exception as error:
            # Starlette's ServerErrorMiddleware (which runs the
            # registered `Exception` handler) sits OUTSIDE this
            # middleware and always re-raises after handling, so relying
            # on that handler alone would silently skip the
            # X-Request-ID header and the analytics write for every
            # real 500 -- exactly the case most worth logging. Handling
            # it here instead makes this the actual, sole source of
            # truth for a sanitized 500 response.
            logger.error(
                "unhandled_exception",
                extra={"request_id": request_id, "path": request.url.path, "error": repr(error)},
            )
            response = JSONResponse(
                status_code=500,
                content=_error_body(500, "An unexpected error occurred. Please try again.", request_id),
            )

        latency_ms = round((time.monotonic() - start) * 1000)

        response.headers["X-Request-ID"] = request_id

        if self.analytics_database is not None:

            extra = getattr(request.state, "analytics_extra", {}) or {}

            try:
                self.analytics_database.record_request(
                    request_id=request_id,
                    endpoint=request.url.path,
                    method=request.method,
                    status_code=response.status_code,
                    latency_ms=latency_ms,
                    user_id=extra.get("user_id"),
                    pipeline=extra.get("pipeline"),
                    tool_calls=extra.get("tool_calls"),
                    intent=extra.get("intent"),
                    voice_op=extra.get("voice_op"),
                    audio_seconds=extra.get("audio_seconds"),
                    error_category=_error_category(response.status_code),
                )
            except Exception as error:
                # Analytics must never break a real response.
                logger.error("analytics_write_failed", extra={"request_id": request_id, "error": str(error)})

        return response


def register_error_handlers(app: FastAPI) -> None:
    """
    Sanitized, consistent {"error": {...}} envelope for every error --
    HTTPException keeps its existing status code and message (these
    already never leak internals, e.g. "Chat not found."), a validation
    error reports which fields failed without exposing internals, and
    anything unhandled becomes a generic 500 with full detail only in
    the server log.
    """

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):

        request_id = getattr(request.state, "request_id", "unknown")

        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc.status_code, str(exc.detail), request_id),
            headers=getattr(exc, "headers", None) or {},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):

        request_id = getattr(request.state, "request_id", "unknown")

        fields = ", ".join(".".join(str(part) for part in error["loc"][1:]) for error in exc.errors()) or "request"

        return JSONResponse(
            status_code=422,
            content=_error_body(422, f"Invalid request: check {fields}.", request_id),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):

        request_id = getattr(request.state, "request_id", "unknown")

        logger.error(
            "unhandled_exception",
            extra={"request_id": request_id, "path": request.url.path, "error": repr(exc)},
        )

        return JSONResponse(
            status_code=500,
            content=_error_body(500, "An unexpected error occurred. Please try again.", request_id),
        )
