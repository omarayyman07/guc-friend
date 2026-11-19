import json
from typing import Literal
import os
from urllib.parse import unquote
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr, model_serializer

from .ai.orchestrator import Orchestrator
from .auth.database import UserDatabase
from .auth.dependencies import get_current_user, require_admin, set_auth_service
from .auth.models import LoginRequest, RegisterRequest, TokenResponse, UserPublic
from .auth.service import AuthService
from .chat.service import ChatService
from .config import (
    MAIL_RELAY_TOKEN_SHA256,
    CORS_ALLOWED_ORIGINS,
    DAILY_QUESTION_LIMIT_PER_USER,
    GROQ_API_KEY,
    MAX_HISTORY_MESSAGES,
    MAX_QUESTION_LENGTH,
    REGISTRATION_INVITE_CODES,
    RETRIEVAL_TOP_K,
    VOICE_MAX_SESSION_TURNS,
    VOICE_MAX_TURN_SECONDS,
    VOICE_MIN_SPEECH_MS,
    VOICE_SILENCE_MS,
)
from .core.analytics import AnalyticsDatabase
from .core.rate_limit import rate_limit
from .core.request_context import RequestIDMiddleware, register_error_handlers
from .guc_sources.client import GucAuthError, GucSession, GucUnreachable, username_from_email
from .guc_sources.jobs import ConnectBusy, ConnectJobs
from .guc_sources.service import GucSourcesService
from .llm.provider import LLMProvider
from .mail.dependencies import get_ingest_user, set_mail_service
from .mail.models import IngestBatch
from .mail.relay import ImportBusy, ImportRelay, QueueFull
from .mail.service import MailService
from .memory.models import MemoryRecord
from .memory.service import MemoryService
from .observability.logging import get_logger
from .rag.reranker import Reranker
from .rag.retriever import Retriever
from .voice.models import TTSRequest, VoiceError, VoiceSessionTelemetry
from .voice.service import VoiceService


logger = get_logger("api")


# A production image builds the frontend and points FRONTEND_DIST at it,
# which makes this one process serve both the API and the UI (one host,
# no cross-origin requests, no CORS config to get wrong). Opt-in by
# design: a stale local frontend/dist must never silently change how
# dev or the test suite behave, so an unset FRONTEND_DIST serves no
# static files at all and Vite keeps owning the UI on :5173.
_frontend_dist_env = os.getenv("FRONTEND_DIST", "").strip()
FRONTEND_DIST = Path(_frontend_dist_env) if _frontend_dist_env else None
SERVE_FRONTEND = (
    FRONTEND_DIST is not None and FRONTEND_DIST.is_dir() and (FRONTEND_DIST / "index.html").is_file()
)


app = FastAPI(
    title="GUC Friend API",
    description="AI-powered GUC student assistant",
    version="1.0.0",
)


class HistoryMessage(BaseModel):

    role: str
    content: str


class QuestionRequest(BaseModel):

    chat_id: str | None = None
    question: str
    history: list[HistoryMessage] = Field(
        default_factory=list
    )
    # "voice": the answer will be read aloud (interactive voice mode), so
    # the orchestrator asks for a short, spoken-style reply.
    mode: Literal["text", "voice"] = "text"


class Source(BaseModel):

    document: str
    page: int | None = None
    # Older-ingested documents used a string chunk id (e.g.
    # "page_1_chunk_0"); newer ones use a plain int. Accept both.
    chunk_id: int | str | None = None
    relevance: float | None = None
    # Email citations (the user's own synced GUC inbox): type="email",
    # document = subject. Absent for ordinary document sources.
    type: str | None = None
    sender: str | None = None
    received_at: str | None = None
    # GUC sources (CMS / portal / public website): course code, CMS week, page URL.
    course: str | None = None
    week: str | None = None
    url: str | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_email_fields(self, handler):
        # Document sources keep their exact pre-existing shape (no null
        # email keys), so /ask still matches what the chat stores.
        data = handler(self)
        for key in ("type", "sender", "received_at", "course", "week", "url"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class Verification(BaseModel):

    status: str
    overlap: float | None = None


class QuestionResponse(BaseModel):

    chat_id: str
    message_id: int | None = None
    answer: str
    sources: list[Source]
    verification: Verification | None = None
    confidence: str | None = None


class CreateChatRequest(BaseModel):

    title: str = "New Chat"


class UpdateChatRequest(BaseModel):

    title: str


class UpdateMemoryRequest(BaseModel):
    """Phase 11: a direct user-initiated correction (explicitly deferred in Phase 3)."""

    memory: str | None = None
    importance: str | None = None


class FeedbackRequest(BaseModel):

    chat_id: str
    message_id: int
    rating: str
    reason: str | None = None
    comment: str | None = None


print("Starting GUC Friend...")


print("Initializing chat database...")

chat_service = ChatService()

print("Chat database ready.")


retriever = Retriever(
    top_k=RETRIEVAL_TOP_K
)

reranker = Reranker()

llm = LLMProvider()

memory_service = MemoryService(
    embedding_model=retriever.embedding_model,
    llm_client=llm.client,
)

# Per-user GUC email pushed by the owner's mail sync agent (mail_agent/).
# Reuses the already-loaded embedding model; holds no GUC credential.
mail_service = MailService(embedding_model=retriever.embedding_model)
set_mail_service(mail_service)
import_relay = ImportRelay(token_sha256=MAIL_RELAY_TOKEN_SHA256)

# CMS + student portal (collected on "Connect GUC") and the shipped public
# website index. Reuses the loaded embedding model; holds no GUC credential.
guc_service = GucSourcesService(embedding_model=retriever.embedding_model)
connect_jobs = ConnectJobs(guc_service)

orchestrator = Orchestrator(
    chat_service=chat_service,
    retriever=retriever,
    reranker=reranker,
    llm=llm,
    memory_service=memory_service,
    mail_service=mail_service,
    guc_service=guc_service,
)

print("Initializing auth...")

user_database = UserDatabase()
auth_service = AuthService(database=user_database, chat_database=chat_service.database)
set_auth_service(auth_service)

analytics_database = AnalyticsDatabase()

# Voice (STT + TTS): an interface layer over the same pipeline. Reuses
# the one Groq client -- no second API client. See app/voice/.
voice_service = VoiceService(groq_client=llm.client)

print("Auth ready.")


ASK_ENDPOINTS = ["/ask", "/ask/stream"]


def enforce_daily_question_limit(current_user: UserPublic = Depends(get_current_user)):
    """Per-user rolling-24h question cap (DAILY_QUESTION_LIMIT_PER_USER; 0 = off), counted from request_logs."""

    if DAILY_QUESTION_LIMIT_PER_USER <= 0:
        return

    used = analytics_database.count_user_requests(current_user.id, ASK_ENDPOINTS, since_hours=24)

    if used >= DAILY_QUESTION_LIMIT_PER_USER:
        raise HTTPException(
            status_code=429,
            detail=(
                f"You've reached the limit of {DAILY_QUESTION_LIMIT_PER_USER} questions in 24 hours. "
                "Please try again later. Your chats are saved."
            ),
        )


# Registration order matters here: Starlette applies the *most
# recently added* middleware as the outermost layer. CORSMiddleware
# must wrap RequestIDMiddleware (not the other way around), because
# RequestIDMiddleware's own fallback 500 response (built when it
# catches an exception that escaped everything inside it, including
# CORSMiddleware) is constructed and sent *after* control has already
# passed back out of an inner CORSMiddleware's scope -- an inner CORS
# layer would never see that response to add its headers to it. Adding
# CORS last/outermost means every response leaving RequestIDMiddleware,
# including that fallback 500, passes through CORS's header injection.
# Verified: see tests/test_error_handling.py's
# test_unexpected_500_still_carries_cors_headers_for_allowed_origin.
app.add_middleware(RequestIDMiddleware, analytics_database=analytics_database)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
register_error_handlers(app)


print("GUC Friend backend ready.")


@app.get("/")
def root():

    # With a bundled frontend this path is the app itself; without one
    # it stays the original API banner.
    if SERVE_FRONTEND:
        # no-cache: browsers must re-check the page on every visit, or they
        # keep showing an old version after a deploy (seen 2026-11-19). The
        # JS/CSS it loads have content-hashed names, so those still cache.
        return FileResponse(FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})

    return {
        "name": "GUC Friend",
        "status": "online",
        "version": "1.0.0",
    }


@app.get("/health")
def health():
    """Process-alive check only -- no dependency calls, so this stays cheap even if Chroma/Groq are down."""

    return {
        "status": "healthy",
        # Lets the sign-up form show an invite field only when this
        # deployment actually requires one. A boolean, never the codes.
        "invite_required": bool(REGISTRATION_INVITE_CODES),
    }


@app.get("/ready")
def ready():
    """
    Dependency/config readiness -- cheap checks only, never a real AI
    call (no Groq round-trip, no embedding inference).
    """

    checks = {}
    overall = True

    try:
        chat_service.database.get_chats()
        checks["database"] = "ok"
    except Exception as error:
        checks["database"] = f"error: {error}"
        overall = False

    if retriever.embedding_model is not None:
        checks["embedding_model"] = "ok"
    else:
        checks["embedding_model"] = "not loaded"
        overall = False

    if GROQ_API_KEY:
        checks["groq_api_key"] = "configured"
    else:
        checks["groq_api_key"] = "missing"
        overall = False

    return JSONResponse(
        status_code=200 if overall else 503,
        content={"status": "ready" if overall else "not_ready", "checks": checks},
    )


# =========================================================
# AUTH ENDPOINTS
# =========================================================


@app.post("/auth/register", response_model=TokenResponse, status_code=201)
def register(request: RegisterRequest, _rate_limit=Depends(rate_limit("auth"))):

    try:
        user = auth_service.register(request.email, request.password, request.invite_code)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))

    token = auth_service.issue_token(user)

    return TokenResponse(access_token=token, user=user)


@app.post("/auth/login", response_model=TokenResponse)
def login(request: LoginRequest, _rate_limit=Depends(rate_limit("auth"))):

    user = auth_service.authenticate(request.email, request.password)

    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    token = auth_service.issue_token(user)

    return TokenResponse(access_token=token, user=user)


@app.get("/auth/me", response_model=UserPublic)
def read_current_user(current_user: UserPublic = Depends(get_current_user)):

    return current_user


# =========================================================
# CHAT ENDPOINTS
# =========================================================


@app.post("/chats")
def create_chat(
    request: CreateChatRequest,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    title = request.title.strip()

    if not title:
        title = "New Chat"

    return chat_service.create_chat(
        title=title,
        user_id=current_user.id,
    )


@app.get("/chats")
def list_chats(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    return {
        "chats": chat_service.list_chats(user_id=current_user.id)
    }


@app.get("/chats/{chat_id}")
def get_chat(
    chat_id: str,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    chat = chat_service.get_chat(
        chat_id,
        user_id=current_user.id,
    )

    if chat is None:

        raise HTTPException(
            status_code=404,
            detail="Chat not found.",
        )

    return chat


@app.patch("/chats/{chat_id}")
def update_chat(
    chat_id: str,
    request: UpdateChatRequest,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    chat = chat_service.get_chat(
        chat_id,
        user_id=current_user.id,
    )

    if chat is None:

        raise HTTPException(
            status_code=404,
            detail="Chat not found.",
        )

    title = request.title.strip()

    if not title:

        raise HTTPException(
            status_code=400,
            detail="Chat title cannot be empty.",
        )

    chat_service.update_title(
        chat_id=chat_id,
        title=title,
    )

    return chat_service.get_chat(
        chat_id,
        user_id=current_user.id,
    )


@app.delete("/chats/{chat_id}")
def delete_chat(
    chat_id: str,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    deleted = chat_service.delete_chat(
        chat_id,
        user_id=current_user.id,
    )

    if not deleted:

        raise HTTPException(
            status_code=404,
            detail="Chat not found.",
        )

    return {
        "status": "success",
        "message": "Chat deleted.",
    }


# =========================================================
# ASK
# =========================================================


def _validate_question(request: QuestionRequest) -> str:

    question = request.question.strip()

    if not question:

        raise HTTPException(
            status_code=400,
            detail="Please enter a question.",
        )

    if len(question) > MAX_QUESTION_LENGTH:

        raise HTTPException(
            status_code=400,
            detail=(
                f"Question is too long "
                f"(max {MAX_QUESTION_LENGTH} characters)."
            ),
        )

    return question


def _resolve_chat_or_404(chat_id: str | None, user_id: str):

    resolved_id, _chat = orchestrator.resolve_chat(chat_id, user_id=user_id)

    if resolved_id is None:

        raise HTTPException(
            status_code=404,
            detail="Chat not found.",
        )

    return resolved_id


@app.post(
    "/ask",
    response_model=QuestionResponse,
)
def ask_question(
    request: QuestionRequest,
    http_request: Request,
    background_tasks: BackgroundTasks,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("ai")),
    _daily_quota=Depends(enforce_daily_question_limit),
):

    request_id = http_request.state.request_id
    http_request.state.analytics_extra["user_id"] = current_user.id

    question = _validate_question(request)
    chat_id = _resolve_chat_or_404(request.chat_id, current_user.id)

    fallback_history = [
        {"role": message.role, "content": message.content}
        for message in request.history[-MAX_HISTORY_MESSAGES:]
    ]

    history = orchestrator.resolve_history(chat_id, fallback_history, user_id=current_user.id)

    logger.info(
        "ask_received",
        extra={"request_id": request_id, "chat_id": chat_id, "question_length": len(question)},
    )

    result = orchestrator.process_message(
        chat_id, question, history, request_id=request_id, user_id=current_user.id,
        background_tasks=background_tasks, analytics_sink=http_request.state.analytics_extra,
    )

    return QuestionResponse(**result)


@app.post("/ask/stream")
def ask_question_stream(
    request: QuestionRequest,
    http_request: Request,
    background_tasks: BackgroundTasks,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("ai")),
    _daily_quota=Depends(enforce_daily_question_limit),
):

    request_id = http_request.state.request_id
    http_request.state.analytics_extra["user_id"] = current_user.id

    question = _validate_question(request)
    chat_id = _resolve_chat_or_404(request.chat_id, current_user.id)

    fallback_history = [
        {"role": message.role, "content": message.content}
        for message in request.history[-MAX_HISTORY_MESSAGES:]
    ]

    history = orchestrator.resolve_history(chat_id, fallback_history, user_id=current_user.id)

    logger.info(
        "ask_stream_received",
        extra={"request_id": request_id, "chat_id": chat_id, "question_length": len(question)},
    )

    def event_stream():

        # Sent first so the frontend can attach the streamed tokens to
        # the right chat even for a brand-new chat created just now.
        yield f"event: start\ndata: {json.dumps({'chat_id': chat_id})}\n\n"

        for event, data in orchestrator.process_message_stream(
            chat_id, question, history, request_id=request_id, user_id=current_user.id,
            background_tasks=background_tasks, analytics_sink=http_request.state.analytics_extra,
            reply_mode=request.mode,
        ):

            if event == "token":
                payload = {"delta": data}
            else:
                payload = data

            yield f"event: {event}\ndata: {json.dumps(payload)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# =========================================================
# MEMORY
# =========================================================


@app.get(
    "/memory",
    response_model=list[MemoryRecord],
)
def list_memory(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    return memory_service.list_memories(current_user.id)


@app.patch(
    "/memory/{memory_id}",
    response_model=MemoryRecord,
)
def update_memory(
    memory_id: str,
    payload: UpdateMemoryRequest,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    if payload.memory is None and payload.importance is None:
        raise HTTPException(status_code=400, detail="Provide 'memory' and/or 'importance' to update.")

    updated = memory_service.edit_memory(
        current_user.id, memory_id, memory=payload.memory, importance=payload.importance
    )

    if updated is None:
        raise HTTPException(status_code=404, detail="Memory not found.")

    return updated


@app.delete("/memory/{memory_id}")
def delete_one_memory(
    memory_id: str,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    deleted = memory_service.delete_memory(current_user.id, memory_id)

    if not deleted:

        raise HTTPException(
            status_code=404,
            detail="Memory not found.",
        )

    return {
        "status": "success",
        "message": "Memory deleted.",
    }


@app.delete("/memory")
def delete_all_memory(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    count = memory_service.delete_all_memories(current_user.id)

    return {
        "status": "success",
        "message": "All memories deleted.",
        "count": count,
    }


# =========================================================
# GUC INBOX (personal mail sync agent)
# =========================================================
# The agent runs on the student's own computer, reads their mailbox
# there, and pushes email text here with a revocable ingest token. The
# backend never receives or stores a GUC credential. See
# docs/superpowers/specs/2026-11-17-guc-email-sync-design.md.


def _require_mail_allowed(user: UserPublic) -> None:
    if not mail_service.is_allowed(user.email):
        raise HTTPException(status_code=403, detail="GUC inbox sync isn't enabled for this account.")


@app.get("/mail/status")
def mail_status(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    if not mail_service.is_allowed(current_user.email):
        return {"available": False}

    return {
        "available": True,
        **mail_service.status(current_user.id),
        "import_available": import_relay.configured,
        "import_helper_online": import_relay.online(),
        "import_job": import_relay.latest_for_user(current_user.id),
    }


@app.post("/mail/token")
def create_mail_token(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):
    """Issues a new agent token (shown once) and revokes any previous one."""

    _require_mail_allowed(current_user)

    return {"token": mail_service.database.create_token(current_user.id)}


@app.delete("/mail/token")
def revoke_mail_token(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    return {"revoked": mail_service.database.revoke_tokens(current_user.id)}


@app.delete("/mail")
def delete_all_mail(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):
    """Deletes every synced email of this user and revokes the agent token, so the agent can't silently refill it."""

    mail_service.database.revoke_tokens(current_user.id)
    import_relay.cancel_for_user(current_user.id)
    connect_jobs.cancel(current_user.id)
    guc_service.delete_all(current_user.id)

    return mail_service.delete_all(current_user.id)


def _ingest_user_still_allowed(user_id: str) -> None:
    user = auth_service.get_user(user_id)

    if user is None or not mail_service.is_allowed(user.email):
        raise HTTPException(status_code=403, detail="GUC inbox sync isn't enabled for this account.")


@app.get("/mail/ingest/ping")
def mail_ingest_ping(user_id: str = Depends(get_ingest_user)):

    _ingest_user_still_allowed(user_id)

    return {"ok": True}


@app.post("/mail/ingest")
def mail_ingest(batch: IngestBatch, user_id: str = Depends(get_ingest_user)):

    _ingest_user_still_allowed(user_id)

    return mail_service.ingest(user_id, batch)


# ---- Website import (GUC sign-in typed into GUC Friend) ---------------
# The password is used once by the import relay (a computer inside Egypt,
# see app/mail/relay.py) and is never written to disk or logs here.


class MailImportRequest(BaseModel):
    guc_email: str = Field(min_length=3, max_length=320)
    username: str | None = Field(default=None, max_length=320)
    password: SecretStr = Field(min_length=1, max_length=256)
    months: int = Field(default=3, ge=1, le=6)


@app.post("/mail/import", status_code=202)
def start_mail_import(
    request: MailImportRequest,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("mail_import")),
):

    _require_mail_allowed(current_user)

    guc_email = request.guc_email.strip().lower()

    if "@" not in guc_email:
        raise HTTPException(status_code=400, detail="Enter your full GUC email address.")

    if not import_relay.configured:
        raise HTTPException(status_code=503, detail="Importing with your GUC sign-in isn't set up yet.")

    if not import_relay.online():
        raise HTTPException(
            status_code=503,
            detail="The import helper is offline right now, so nothing was sent. Try again later.",
        )

    try:
        job = import_relay.submit(
            current_user.id,
            guc_email,
            (request.username or "").strip() or guc_email,
            request.password.get_secret_value(),
            request.months,
        )
    except ImportBusy:
        raise HTTPException(status_code=409, detail="An import is already running for your account.")
    except QueueFull:
        raise HTTPException(status_code=503, detail="Too many imports are waiting. Try again in a few minutes.")

    logger.info("mail_import_queued", extra={"months": request.months})

    return job.public()


@app.get("/mail/import")
def get_mail_import(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    return {"job": import_relay.latest_for_user(current_user.id)}


# ---- Connect GUC: CMS + student portal (+ email via the relay) ---------
# The server signs in to the portal ONCE (no retry, so a wrong password
# can't lock the account); only if that works does it collect CMS and
# hand the password to the email relay. The password lives only in the
# GucSession of the background job and is wiped when the job ends.


class GucConnectRequest(BaseModel):
    guc_email: str = Field(min_length=3, max_length=320)
    password: SecretStr = Field(min_length=1, max_length=256)
    months: int = Field(default=3, ge=1, le=6)


@app.post("/guc/connect", status_code=202)
def connect_guc(
    request: GucConnectRequest,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("mail_import")),
):

    _require_mail_allowed(current_user)

    guc_email = request.guc_email.strip().lower()

    if "@" not in guc_email:
        raise HTTPException(status_code=400, detail="Enter your full GUC email address.")

    password = request.password.get_secret_value()
    session = GucSession(username_from_email(guc_email), password)

    # "from None" everywhere below: no exception chain may keep a reference
    # path back to the session's auth object (and so the password).
    try:
        session.verify_portal()
    except GucAuthError:
        session.close()
        raise HTTPException(
            status_code=400,
            detail="GUC rejected that email or password. GUC Friend uses the name before @ as your GUC username.",
        ) from None
    except GucUnreachable:
        session.close()
        raise HTTPException(
            status_code=503, detail="GUC's portal didn't answer. Nothing was collected; try again later."
        ) from None

    try:
        guc_job = connect_jobs.start(current_user.id, session)
    except ConnectBusy:
        session.close()
        raise HTTPException(status_code=409, detail="A GUC connect is already running for your account.") from None

    email = {"status": "unavailable", "job": None}

    if import_relay.configured and import_relay.online():
        try:
            job = import_relay.submit(current_user.id, guc_email, guc_email, password, request.months)
            email = {"status": "queued", "job": job.public()}
        except ImportBusy:
            email = {"status": "busy", "job": None}
        except QueueFull:
            email = {"status": "unavailable", "job": None}

    logger.info("guc_connect_started", extra={"email_status": email["status"]})

    return {"guc_job": guc_job, "email": email}


@app.get("/guc/status")
def guc_status(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    if not mail_service.is_allowed(current_user.email):
        return {"available": False}

    return {
        "available": True,
        **guc_service.status(current_user.id),
        "job": connect_jobs.latest_for_user(current_user.id),
        "email_import_available": import_relay.configured,
        "email_helper_online": import_relay.online(),
    }


@app.delete("/guc")
def delete_guc_data(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    connect_jobs.cancel(current_user.id)

    return guc_service.delete_all(current_user.id)


def _require_relay(request: Request) -> None:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")

    if scheme.lower() != "bearer" or not import_relay.verify_token(token.strip()):
        raise HTTPException(status_code=401, detail="A valid relay token is required.")


class RelayClaimRequest(BaseModel):
    wait_seconds: float = Field(default=20, ge=0, le=25)


@app.post("/mail/relay/claim")
def relay_claim(body: RelayClaimRequest, _relay=Depends(_require_relay)):
    """Long-poll: the relay waits up to wait_seconds for the next import job (with its credentials)."""

    return {"job": import_relay.claim(body.wait_seconds)}


@app.post("/mail/relay/jobs/{job_id}/emails")
def relay_upload(job_id: str, batch: IngestBatch, _relay=Depends(_require_relay)):

    job = import_relay.running_job(job_id)

    if job is None:
        raise HTTPException(status_code=404, detail="No running import with that id.")

    _ingest_user_still_allowed(job.user_id)

    result = mail_service.ingest(job.user_id, batch)
    import_relay.record_upload(job_id, result["accepted"], result["duplicates"])

    return result


class RelayFinishRequest(BaseModel):
    ok: bool
    error: str | None = Field(default=None, max_length=64)


@app.post("/mail/relay/jobs/{job_id}/finish")
def relay_finish(job_id: str, body: RelayFinishRequest, _relay=Depends(_require_relay)):

    if not import_relay.finish(job_id, body.ok, body.error):
        raise HTTPException(status_code=404, detail="No running import with that id.")

    logger.info("mail_import_finished", extra={"ok": body.ok, "error": body.error})

    return {"ok": True}


# =========================================================
# FEEDBACK
# =========================================================


@app.post("/feedback")
def submit_feedback(
    request: FeedbackRequest,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):

    if request.rating not in {"up", "down"}:

        raise HTTPException(
            status_code=400,
            detail="rating must be 'up' or 'down'.",
        )

    chat = chat_service.get_chat(
        request.chat_id,
        user_id=current_user.id,
    )

    if chat is None:

        raise HTTPException(
            status_code=404,
            detail="Chat not found.",
        )

    return chat_service.add_feedback(
        chat_id=request.chat_id,
        message_id=request.message_id,
        rating=request.rating,
        reason=request.reason,
        comment=request.comment,
    )


# =========================================================
# ADMIN / OBSERVABILITY
# =========================================================


@app.get("/admin/metrics")
def admin_metrics(
    since_hours: int = 24,
    _admin: UserPublic = Depends(require_admin),
    _rate_limit=Depends(rate_limit("api")),
):
    """
    Read-only operational summary for the developer/operator: request
    volume, success/error split, latency percentiles, intent and
    pipeline distribution, planner-activation rate, and feedback
    tallies over the last `since_hours` hours. JSON only -- no dashboard
    (Phase 12, Section 28).
    """

    since_hours = max(1, min(since_hours, 24 * 30))

    return analytics_database.summarize(since_hours=since_hours)


# =========================================================
# VOICE (STT + TTS)
# =========================================================
#
# Voice is an interface over the existing pipeline, never a separate
# assistant: /voice/stt returns text that the frontend then sends
# through the unchanged /ask(/stream) route, and /voice/tts speaks an
# answer that was already generated. Neither endpoint touches the
# orchestrator.


@app.get("/voice/config")
def voice_config(
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):
    """
    Capability flags + interactive-voice-mode tuning, so the frontend
    knows whether to show the mic / speaker / Voice-mode controls and
    how to run browser-side turn detection.
    """

    return {
        **voice_service.capabilities(),
        "silence_ms": VOICE_SILENCE_MS,
        "min_speech_ms": VOICE_MIN_SPEECH_MS,
        "max_turn_seconds": VOICE_MAX_TURN_SECONDS,
        "max_session_turns": VOICE_MAX_SESSION_TURNS,
    }


@app.post("/voice/telemetry")
def voice_telemetry(
    telemetry: VoiceSessionTelemetry,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("api")),
):
    """
    One summary row per interactive voice session (frontend-measured
    timings + interruption count). No audio, no transcript text ever
    reaches this endpoint. Feeds the `voice` block of GET /admin/metrics.
    """

    analytics_database.record_voice_session(
        user_id=current_user.id,
        turns=telemetry.turns,
        interruptions=telemetry.interruptions,
        session_ms=telemetry.session_ms,
        stt_ms_p50=telemetry.stt_ms_p50,
        ttfa_ms_p50=telemetry.ttfa_ms_p50,
        turn_ms_p50=telemetry.turn_ms_p50,
    )

    return {"status": "recorded"}


@app.post("/voice/stt")
async def voice_stt(
    http_request: Request,
    language: str | None = None,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("voice")),
):
    """
    Transcribe an uploaded recording. Body is the raw audio bytes; the
    Content-Type header carries the format (e.g. audio/webm). Returns
    {transcript, normalized, language, duration_seconds} -- the frontend
    then sends `normalized` through /ask itself.
    """

    request_id = http_request.state.request_id
    http_request.state.analytics_extra["user_id"] = current_user.id
    http_request.state.analytics_extra["voice_op"] = "stt"

    content_type = http_request.headers.get("content-type", "application/octet-stream")
    audio = await http_request.body()

    # Recent conversation text, sent in a header (never the URL, which
    # lands in access logs) to bias Whisper toward words just used.
    context = unquote(http_request.headers.get("x-stt-context", ""))[:600] or None

    log_extra = {"request_id": request_id, "user_id": current_user.id}

    try:
        result = voice_service.transcribe(audio, content_type, language, log_extra=log_extra, context=context)
    except VoiceError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message)

    if result.get("duration_seconds") is not None:
        http_request.state.analytics_extra["audio_seconds"] = result["duration_seconds"]

    return result


@app.post("/voice/tts")
def voice_tts(
    request: TTSRequest,
    http_request: Request,
    current_user: UserPublic = Depends(get_current_user),
    _rate_limit=Depends(rate_limit("voice")),
):
    """
    Speak an already-generated answer. The displayed text stays
    authoritative -- this only returns audio for it. A failure here
    never affects the answer the user is already reading.
    """

    request_id = http_request.state.request_id
    http_request.state.analytics_extra["user_id"] = current_user.id
    http_request.state.analytics_extra["voice_op"] = "tts"

    log_extra = {"request_id": request_id, "user_id": current_user.id}

    try:
        result = voice_service.synthesize(
            request.text, request.language, user_id=current_user.id, log_extra=log_extra
        )
    except VoiceError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message)

    return Response(
        content=result.audio,
        media_type=result.media_type,
        headers={"Cache-Control": "no-store"},
    )


# Mounted last, so every API route declared above wins the path match
# first and only unclaimed paths (/assets/*, favicon, etc.) fall here.
if SERVE_FRONTEND:
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
    logger.info("frontend_mounted", extra={"path": str(FRONTEND_DIST)})
