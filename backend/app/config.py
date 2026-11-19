import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# On Windows, stdout/stderr default to the legacy console codepage (e.g.
# cp1252), which cannot encode many characters LLM output commonly contains
# (narrow no-break spaces, smart quotes, em-dashes, etc.). Without this, a
# plain print() of such text raises UnicodeEncodeError and crashes whatever
# call triggered it. Force UTF-8 with a safe fallback instead of crashing.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parents[2]

load_dotenv(BASE_DIR / ".env")

APP_NAME = "GUC Friend"
APP_VERSION = "0.1.0"

DATA_DIR = BASE_DIR / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"

# Env-overridable so a deployment can put the knowledge base and the
# mutable databases wherever that host actually offers storage (a
# mounted volume, a baked-in image path) without the repo layout having
# to match. Unset, these resolve exactly as before.
VECTOR_DB_DIR = Path(os.getenv("VECTOR_DB_DIR") or BASE_DIR / "chroma_db")

# Phase 8: the lexical/exact-match index (SQLite FTS5) and the document
# metadata/relationship registry live in their own file, separate from
# Chroma (embeddings) and guc_friend.db (chats/memory/auth/analytics).
KNOWLEDGE_INDEX_PATH = Path(os.getenv("KNOWLEDGE_INDEX_PATH") or BASE_DIR / "knowledge_index.db")

GROQ_API_KEY = os.getenv("GROQ_API_KEY")

# LLM / embedding models. Env-overridable; defaults match what has
# been running and verified all along.
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")

# Cheap, non-final-answer LLM calls (query rewriting, conversation
# summarization) can be routed to a smaller/faster model. Defaults to
# LLM_MODEL itself, so behavior is unchanged unless this is explicitly
# set to something else -- answer generation always uses LLM_MODEL.
LLM_MODEL_LIGHT = os.getenv("LLM_MODEL_LIGHT", LLM_MODEL)

# Retrieval / reranking tuning.
RETRIEVAL_TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "15"))
RERANK_TOP_K = int(os.getenv("RERANK_TOP_K", "5"))

# Request limits.
MAX_QUESTION_LENGTH = int(os.getenv("MAX_QUESTION_LENGTH", "4000"))
MAX_HISTORY_MESSAGES = int(os.getenv("MAX_HISTORY_MESSAGES", "16"))

# Generation tuning.
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "1500"))
# How long gpt-oss "thinks" before answering: low|medium|high. Reasoning
# happens before the first visible word, so it directly sets how long the
# student waits. "low" keeps chat snappy; raise it only if answers get
# noticeably worse.
LLM_REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "low").lower()
# Older turns re-sent to the model are cut to this many characters each,
# so a longer conversation memory doesn't blow the per-minute token limit.
HISTORY_MESSAGE_MAX_CHARS = int(os.getenv("HISTORY_MESSAGE_MAX_CHARS", "1200"))

# Verification / regeneration.
VERIFICATION_ENABLED = os.getenv("VERIFICATION_ENABLED", "true").lower() == "true"
MAX_REGENERATION_RETRIES = int(os.getenv("MAX_REGENERATION_RETRIES", "1"))

# Intent classification confidence thresholds. These are heuristic
# cutoffs, not statistical guarantees -- HIGH is required before the
# orchestrator trusts a classification enough to take a shortcut
# pipeline (skip retrieval/generation entirely); anything below that
# falls back to the safe, evidence-gathering knowledge pipeline rather
# than acting on an uncertain guess.
INTENT_CONFIDENCE_HIGH = float(os.getenv("INTENT_CONFIDENCE_HIGH", "0.75"))
INTENT_CONFIDENCE_LOW = float(os.getenv("INTENT_CONFIDENCE_LOW", "0.4"))

# Conversation summarization: once a chat has more than this many
# messages, older ones are compacted into a summary instead of sent
# in full on every turn.
SUMMARIZE_AFTER_MESSAGES = int(os.getenv("SUMMARIZE_AFTER_MESSAGES", "12"))
RECENT_MESSAGES_KEPT_VERBATIM = int(os.getenv("RECENT_MESSAGES_KEPT_VERBATIM", "6"))

# Caching.
CACHE_ENABLED = os.getenv("CACHE_ENABLED", "true").lower() == "true"
CACHE_MAX_ENTRIES = int(os.getenv("CACHE_MAX_ENTRIES", "256"))

# Streaming can be turned off to force every client onto the
# non-streaming /ask path (e.g. for debugging) without code changes.
STREAMING_ENABLED = os.getenv("STREAMING_ENABLED", "true").lower() == "true"

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# Memory (Phase 3): durable, user-scoped facts extracted selectively
# from conversations, retrieved only when relevant. All bounded and
# non-fatal on failure -- see app/memory/.
MEMORY_ENABLED = os.getenv("MEMORY_ENABLED", "true").lower() == "true"
MEMORY_MAX_RESULTS = int(os.getenv("MEMORY_MAX_RESULTS", "5"))
# Rough character budget for the injected memory block. The project
# has no real tokenizer anywhere (MAX_QUESTION_LENGTH is char-based
# too), so this is a proxy, not an exact token count.
MEMORY_MAX_CONTEXT_TOKENS = int(os.getenv("MEMORY_MAX_CONTEXT_TOKENS", "300"))
# Extractions below this confidence are not stored at all.
MEMORY_MIN_CONFIDENCE = float(os.getenv("MEMORY_MIN_CONFIDENCE", "0.5"))
# Cosine-similarity floor for a memory to be considered relevant to the
# current question during retrieval.
MEMORY_MIN_RELEVANCE = float(os.getenv("MEMORY_MIN_RELEVANCE", "0.35"))
# Cosine-similarity floor for a new extraction to be considered a
# possible restatement/contradiction of an existing memory, worth
# asking the extractor to disambiguate rather than storing as new.
# Empirically calibrated against the real embedding model (bge-small):
# a pure restatement ("X major" vs "studying X") scored ~0.82, but a
# genuine contradiction ("taking MATH 301" vs "dropped MATH 301")
# scored only ~0.75 -- opposite meaning still shares most of the
# sentence's vocabulary. The threshold has to catch both, since the
# LLM (not this score) makes the final same-fact/contradiction/
# unrelated call; this only decides what's worth showing it.
MEMORY_DEDUP_SIMILARITY = float(os.getenv("MEMORY_DEDUP_SIMILARITY", "0.65"))
# LOW-importance memories expire after this many days; MEDIUM/HIGH
# never auto-expire.
MEMORY_RETENTION_DAYS = int(os.getenv("MEMORY_RETENTION_DAYS", "180"))
# Phase 11: TEMPORARY-type memories ("for this conversation, use Java")
# always get a short, forced TTL regardless of importance -- distinct
# from MEMORY_RETENTION_DAYS (which governs LOW-importance memories of
# every other type, and resolved goals). See app/memory/lifecycle.py.
MEMORY_TEMPORARY_RETENTION_HOURS = int(os.getenv("MEMORY_TEMPORARY_RETENTION_HOURS", "24"))

# Tools (Phase 4): a global kill switch, a per-request safety cap on
# how many tool calls one request may make, and a wall-clock timeout
# enforced around every tool execution. See app/ai/tools/registry.py.
TOOLS_ENABLED = os.getenv("TOOLS_ENABLED", "true").lower() == "true"
# Raised from Phase 4's original default of 5 to 10 for Phase 10: a
# single-shot request still only ever makes 1-2 calls (unaffected), but
# a planned multi-step request can now make up to 1 (generic memory
# retrieval, unconditional) + PLANNER_MAX_TOOL_CALLS (default 6) without
# tripping this shared, request-wide cap before the planner's own,
# stricter sub-budget even gets a chance to apply -- Phase 4's own
# docstring already anticipated this ("a safety net for future
# multi-step workflows, not something current behavior approaches").
MAX_TOOL_CALLS_PER_REQUEST = int(os.getenv("MAX_TOOL_CALLS_PER_REQUEST", "10"))
TOOL_TIMEOUT_SECONDS = float(os.getenv("TOOL_TIMEOUT_SECONDS", "10"))

# Verification (Phase 5): VERIFICATION_ENABLED and MAX_REGENERATION_RETRIES
# above already ARE this phase's "enable verification" / "max attempts"
# controls -- reused as-is rather than duplicated under new names. This
# is the new piece: the PASS/REVISE boundary for the aggregate
# evidence-supported score computed by app/ai/verification/service.py.
VERIFICATION_CONFIDENCE_THRESHOLD = float(os.getenv("VERIFICATION_CONFIDENCE_THRESHOLD", "0.5"))
# Defined for a future semantic-judgment escalation (see
# app/ai/verification/service.py's module docstring) -- not called in
# this pass; deterministic checks (word-overlap + numeric consistency)
# handle v1 with zero added Groq calls.
VERIFICATION_MODEL = os.getenv("VERIFICATION_MODEL", LLM_MODEL_LIGHT)

# Evaluation (Phase 6): regression thresholds for `python -m
# app.ai.evaluation.runner` -- only for metrics the golden dataset
# actually computes. A run's measured value falling below its
# threshold is what makes evaluation a regression *check*, not just a
# report. EVAL_LIVE_MAX_CASES bounds the optional --live mode so it
# can never accidentally run the whole dataset against real Groq.
EVAL_MIN_PASS_RATE = float(os.getenv("EVAL_MIN_PASS_RATE", "0.8"))
EVAL_MIN_INTENT_ACCURACY = float(os.getenv("EVAL_MIN_INTENT_ACCURACY", "0.85"))
EVAL_MIN_RETRIEVAL_RECALL_AT_3 = float(os.getenv("EVAL_MIN_RETRIEVAL_RECALL_AT_3", "0.7"))
EVAL_MIN_VERIFICATION_ACCURACY = float(os.getenv("EVAL_MIN_VERIFICATION_ACCURACY", "0.8"))
EVAL_LIVE_MAX_CASES = int(os.getenv("EVAL_LIVE_MAX_CASES", "5"))

# Auth (Phase 7): JWT-based authentication replacing the single local
# identity. JWT_SECRET_KEY has no safe default in production -- a
# random one is generated per-process if unset so local dev never
# crashes, but every restart invalidates existing tokens, which is
# exactly the visible nudge to set a real one before deploying.
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY") or __import__("secrets").token_hex(32)
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))

# "production" gates behavior that is only safe/desired once real
# deployment config (CORS origins, JWT secret, HSTS) is actually set up.
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")

# CORS: comma-separated origin list. Defaults to the existing dev
# frontend origins so local behavior is unchanged unless overridden.
CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if origin.strip()
]

# Invite-only registration: a comma-separated allowlist of codes. Empty
# (the default) means open registration, which keeps local dev and the
# existing test suite working unchanged. Set this for any public
# deployment -- it is the only thing between a public URL and strangers
# consuming the single shared Groq quota.
REGISTRATION_INVITE_CODES = [
    code.strip() for code in os.getenv("REGISTRATION_INVITE_CODES", "").split(",") if code.strip()
]

# Rate limiting (Phase 7): per-minute request caps, enforced per
# dependency-declared tier (see app/core/rate_limit.py) rather than
# globally, so auth/normal/AI-expensive endpoints can carry different
# limits. In-memory by design -- see RateLimiter's docstring for why
# Redis is not introduced now.
RATE_LIMIT_AUTH_PER_MINUTE = int(os.getenv("RATE_LIMIT_AUTH_PER_MINUTE", "10"))
RATE_LIMIT_API_PER_MINUTE = int(os.getenv("RATE_LIMIT_API_PER_MINUTE", "120"))
RATE_LIMIT_AI_PER_MINUTE = int(os.getenv("RATE_LIMIT_AI_PER_MINUTE", "20"))

# Daily question quota per user: the per-minute caps above stop bursts but
# not total daily volume, which is what exhausts a shared Groq quota once
# the app is public. Counts a user's successful /ask + /ask/stream requests
# over a rolling 24h window from request_logs (persistent, so a restart
# doesn't reset anyone's count). 0 = unlimited -- the default, so local
# dev and the test suite are unaffected; set it in production.
DAILY_QUESTION_LIMIT_PER_USER = int(os.getenv("DAILY_QUESTION_LIMIT_PER_USER", "0"))

# Knowledge engine (Phase 8): hybrid retrieval tuning. Kept to the small
# set of knobs that actually change behavior -- see app/rag/retriever.py,
# app/rag/fusion.py, app/rag/reranker.py.
LEXICAL_SEARCH_ENABLED = os.getenv("LEXICAL_SEARCH_ENABLED", "true").lower() == "true"
# Standard Reciprocal Rank Fusion constant (the literature's usual
# default) -- higher flattens the influence of rank differences.
HYBRID_FUSION_K = int(os.getenv("HYBRID_FUSION_K", "60"))
# Bounded query expansion (course-code canonicalization + the small
# abbreviation map in app/rag/normalization.py) -- never dozens of
# variants per question.
MAX_QUERY_EXPANSIONS = int(os.getenv("MAX_QUERY_EXPANSIONS", "2"))
# Below this best-candidate rerank score, retrieval is treated as
# insufficient evidence (a real "no reliable answer" outcome) rather than
# generating from noise. Informed by context_manager.py's existing
# MIN_EVIDENCE_SCORE=0.05 (evidence worth showing the LLM at all) -- this
# is a stricter floor (worth answering from at all).
MIN_RETRIEVAL_CONFIDENCE_SCORE = float(os.getenv("MIN_RETRIEVAL_CONFIDENCE_SCORE", "0.12"))
# Diversity cap: no single document may occupy more than this fraction of
# the final reranked top_k, so a multi-document question isn't
# accidentally dominated by one source with many chunks.
MAX_CHUNKS_PER_DOCUMENT_FRACTION = float(os.getenv("MAX_CHUNKS_PER_DOCUMENT_FRACTION", "0.6"))

# Conversation intelligence (Phase 9): bounded conversation-state sizing
# and the deterministic reference-resolver's confidence gate. State is
# derived fresh from history each request (never persisted), so these
# only bound how much of it is kept in memory for one request -- see
# app/ai/dialogue/.
DIALOGUE_MAX_TRACKED_ENTITIES = int(os.getenv("DIALOGUE_MAX_TRACKED_ENTITIES", "8"))
DIALOGUE_MAX_TOPIC_HISTORY = int(os.getenv("DIALOGUE_MAX_TOPIC_HISTORY", "5"))
DIALOGUE_MAX_ANSWER_ITEMS = int(os.getenv("DIALOGUE_MAX_ANSWER_ITEMS", "10"))
# Deliberately separate from INTENT_CONFIDENCE_HIGH/LOW -- the resolver's
# candidate-scoring scale is not the same thing as intent-classification
# confidence, so reusing those thresholds would be a category error, not
# reuse. HIGH auto-resolves; below LOW is genuine ambiguity -> a
# clarification question, never a guess.
DIALOGUE_RESOLUTION_CONFIDENCE_HIGH = float(os.getenv("DIALOGUE_RESOLUTION_CONFIDENCE_HIGH", "0.75"))
DIALOGUE_RESOLUTION_CONFIDENCE_LOW = float(os.getenv("DIALOGUE_RESOLUTION_CONFIDENCE_LOW", "0.35"))

# Planning (Phase 10): a bounded planner/executor for the minority of
# questions that genuinely need multi-step evidence-gathering (see
# app/ai/planning/). All limits are hard caps enforced by PlanExecutor,
# not suggestions -- when one is hit, execution stops and returns
# whatever evidence was gathered so far (Section 16). PLANNER_ENABLED is
# a global kill switch, same pattern as TOOLS_ENABLED/VERIFICATION_ENABLED.
PLANNER_ENABLED = os.getenv("PLANNER_ENABLED", "true").lower() == "true"
PLANNER_MAX_STEPS = int(os.getenv("PLANNER_MAX_STEPS", "6"))
# The planner's own sub-budget, checked by PlanExecutor in addition to
# (never instead of) the shared per-request ToolCallBudget's own hard
# cap -- see app/ai/tools/registry.py.
PLANNER_MAX_TOOL_CALLS = int(os.getenv("PLANNER_MAX_TOOL_CALLS", "6"))
PLANNER_MAX_RETRIEVAL_ROUNDS = int(os.getenv("PLANNER_MAX_RETRIEVAL_ROUNDS", "4"))
PLANNER_MAX_REPLANS = int(os.getenv("PLANNER_MAX_REPLANS", "2"))
PLANNER_TIMEOUT = float(os.getenv("PLANNER_TIMEOUT", "20.0"))

# Voice interface (STT + TTS). Voice is an interface over the existing
# text pipeline -- the transcript goes through the unchanged /ask route
# and TTS speaks an already-generated answer. Providers are swappable
# ("groq" | "mock"); "mock" needs no API key and is what the test suite
# and offline local dev use. See app/voice/.
VOICE_ENABLED = os.getenv("VOICE_ENABLED", "true").lower() == "true"

STT_ENABLED = os.getenv("STT_ENABLED", "true").lower() == "true"
STT_PROVIDER = os.getenv("STT_PROVIDER", "groq").lower()
STT_MODEL = os.getenv("STT_MODEL", "whisper-large-v3")
# "auto" lets Whisper detect the language (English / Arabic / mixed);
# set "en" or "ar" to force one.
STT_LANGUAGE = os.getenv("STT_LANGUAGE", "auto").lower()
# Hard byte cap on an upload (the reliable server-side guard). The
# second cap is enforced client-side by auto-stopping the recorder.
STT_MAX_AUDIO_BYTES = int(os.getenv("STT_MAX_AUDIO_BYTES", str(10 * 1024 * 1024)))
STT_MAX_AUDIO_SECONDS = int(os.getenv("STT_MAX_AUDIO_SECONDS", "120"))

TTS_ENABLED = os.getenv("TTS_ENABLED", "true").lower() == "true"
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "groq").lower()
# Groq's TTS is Canopy Labs Orpheus (the older PlayAI models were
# decommissioned). Separate English / Arabic models, routed per answer
# by dominant script (see app/voice/providers/groq_tts.py). Model and
# voice names track Groq's current catalogue -- confirm them (and accept
# the model terms once) in the Groq console; override here if they move.
TTS_MODEL = os.getenv("TTS_MODEL", "canopylabs/orpheus-v1-english")
TTS_MODEL_ARABIC = os.getenv("TTS_MODEL_ARABIC", "canopylabs/orpheus-arabic-saudi")
# Confirmed live against the real API (see CLAUDE.md's voice-mode entry):
# orpheus-v1-english accepts {autumn, diana, hannah, austin, daniel, troy};
# orpheus-arabic-saudi accepts {fahad, sultan, noura, lulwa, aisha, abdullah}.
TTS_VOICE = os.getenv("TTS_VOICE", "autumn")
TTS_VOICE_ARABIC = os.getenv("TTS_VOICE_ARABIC", "fahad")
TTS_FORMAT = os.getenv("TTS_FORMAT", "wav")
TTS_MAX_CHARS = int(os.getenv("TTS_MAX_CHARS", "4000"))
# Off by default: a memory-personalized answer can contain the user's
# own facts, so a process-wide cache would be a cross-user privacy risk.
# The extension point is a per-user cache -- see app/voice/service.py.
TTS_CACHE_ENABLED = os.getenv("TTS_CACHE_ENABLED", "false").lower() == "true"

# Interactive voice mode: browser-side turn detection tuning, served to
# the frontend via GET /voice/config. Voice mode is a frontend
# controller over the same /voice/stt + /ask/stream + /voice/tts
# endpoints -- these only bound how it behaves, there is no server-side
# voice loop. See docs/VOICE.md and frontend/src/voice/.
VOICE_SILENCE_MS = int(os.getenv("VOICE_SILENCE_MS", "900"))
VOICE_MIN_SPEECH_MS = int(os.getenv("VOICE_MIN_SPEECH_MS", "250"))
VOICE_MAX_TURN_SECONDS = int(os.getenv("VOICE_MAX_TURN_SECONDS", "45"))
VOICE_MAX_SESSION_TURNS = int(os.getenv("VOICE_MAX_SESSION_TURNS", "60"))

# Raised from 15: sentence-chunked TTS in voice mode makes several
# /voice/tts calls per turn (one per spoken sentence), plus one
# /voice/stt -- a normal conversation pace is a handful of turns a
# minute, so 60/min leaves headroom without being an abuse ceiling.
RATE_LIMIT_VOICE_PER_MINUTE = int(os.getenv("RATE_LIMIT_VOICE_PER_MINUTE", "60"))

# Personal GUC inbox sync (see docs/superpowers/specs/2026-11-17-guc-email-sync-design.md).
# The standalone agent in mail_agent/ reads the mailbox on the owner's own
# computer and pushes email text here with a revocable ingest token -- the
# backend never holds a GUC credential. Pilot gate: only these GUC Friend
# account emails may use it; empty means the feature is off for everyone.
MAIL_SYNC_ALLOWED_EMAILS = {
    email.strip().lower()
    for email in os.getenv("MAIL_SYNC_ALLOWED_EMAILS", "").split(",")
    if email.strip()
}
MAIL_MIN_RELEVANCE = float(os.getenv("MAIL_MIN_RELEVANCE", "0.55"))
MAIL_TOP_K = int(os.getenv("MAIL_TOP_K", "4"))
MAIL_CONTEXT_MAX_CHARS = int(os.getenv("MAIL_CONTEXT_MAX_CHARS", "3000"))
RATE_LIMIT_MAIL_INGEST_PER_MINUTE = int(os.getenv("RATE_LIMIT_MAIL_INGEST_PER_MINUTE", "30"))
# Website import: the student types their GUC sign-in into GUC Friend and a
# relay on a computer inside Egypt (GUC mail doesn't answer the US host) signs
# in and imports. Only the SHA-256 of the relay's token is configured here;
# empty means website import is off. See app/mail/relay.py.
MAIL_RELAY_TOKEN_SHA256 = os.getenv("MAIL_RELAY_TOKEN_SHA256", "").strip().lower()
RATE_LIMIT_MAIL_IMPORT_PER_MINUTE = int(os.getenv("RATE_LIMIT_MAIL_IMPORT_PER_MINUTE", "3"))

# ---- GUC sources: CMS, student portal, public website (2026-11-19) ----
# See docs/superpowers/specs/2026-11-19-guc-sources-design.md.
# GUC_MIN_RELEVANCE was calibrated with bge-small on chunks built from the
# anonymised real CMS/portal pages (2026-11-19): six questions those pages
# answer scored 0.751-0.852 (quiz 7, lecture 8, Saturday MATH 501 tutorial,
# milestone 2 deadline, cancelled lecture, compensation lecture); six they
# don't scored 0.460-0.659 (tuition refunds, GUC founder, bus subscription,
# library hours...). 0.70 sits between; mail's keyword and course-code rules
# still apply on top.
GUC_MIN_RELEVANCE = float(os.getenv("GUC_MIN_RELEVANCE", "0.70"))
# Public-website pages are long prose, so genuinely relevant ones score
# lower (measured 2026-11-19 against the crawled site: "Is there a bus
# service?" -> Transportation 0.594, health clinic 0.70, calendar 0.786);
# unrelated questions topped out at 0.538-0.686 and are mostly removed by
# the shared-keyword rule. 0.58 keeps the real ones.
GUC_SITE_MIN_RELEVANCE = float(os.getenv("GUC_SITE_MIN_RELEVANCE", "0.58"))
GUC_TOP_K = int(os.getenv("GUC_TOP_K", "4"))
GUC_STALE_DAYS = int(os.getenv("GUC_STALE_DAYS", "3"))
SITE_INDEX_PATH = Path(os.getenv("SITE_INDEX_PATH") or BASE_DIR / "site_index.db")


RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
PROCESSED_DATA_DIR.mkdir(parents=True, exist_ok=True)
VECTOR_DB_DIR.mkdir(parents=True, exist_ok=True)