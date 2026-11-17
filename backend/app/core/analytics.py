"""
Minimal persistent usage analytics -- one table, written once per
request. No dashboard, no token-usage estimate (Phase 6 already
established the project has no real capture for that; inventing a
number here would violate the same "never fake it" rule).
"""

import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..chat.database import DATABASE_PATH
from ..db_utils import ensure_column


class AnalyticsDatabase:

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or DATABASE_PATH

        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._initialize()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row

        try:
            yield connection
        finally:
            connection.close()

    def _initialize(self):

        with self._connect() as connection:

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS request_logs (
                    id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    method TEXT NOT NULL,
                    user_id TEXT,
                    status_code INTEGER NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    pipeline TEXT,
                    tool_calls INTEGER,
                    intent TEXT,
                    error_category TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )

            # Phase 12: `intent` was added after the table already
            # existed in the wild -- backfill the column on older DBs.
            ensure_column(connection, "request_logs", "intent", "intent TEXT")
            # Voice feature: which voice op a request was ("stt"/"tts"),
            # and the audio length in seconds for an STT request.
            ensure_column(connection, "request_logs", "voice_op", "voice_op TEXT")
            ensure_column(connection, "request_logs", "audio_seconds", "audio_seconds REAL")

            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_request_logs_created_at ON request_logs(created_at)"
            )

            # Interactive voice mode writes one summary row per session
            # (frontend-measured timings + interruption count -- no audio,
            # no transcripts). Kept in its own table rather than shoehorned
            # into request_logs, which is one-row-per-HTTP-request.
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS voice_sessions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT,
                    turns INTEGER NOT NULL,
                    interruptions INTEGER NOT NULL,
                    stt_ms_p50 REAL,
                    ttfa_ms_p50 REAL,
                    turn_ms_p50 REAL,
                    session_ms REAL NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_voice_sessions_created_at ON voice_sessions(created_at)"
            )

            connection.commit()

    def record_request(
        self,
        request_id: str,
        endpoint: str,
        method: str,
        status_code: int,
        latency_ms: int,
        user_id: str | None = None,
        pipeline: str | None = None,
        tool_calls: int | None = None,
        error_category: str | None = None,
        intent: str | None = None,
        voice_op: str | None = None,
        audio_seconds: float | None = None,
    ) -> None:

        with self._connect() as connection:

            connection.execute(
                """
                INSERT INTO request_logs (
                    id, request_id, endpoint, method, user_id, status_code,
                    latency_ms, pipeline, tool_calls, intent, error_category,
                    voice_op, audio_seconds, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    request_id,
                    endpoint,
                    method,
                    user_id,
                    status_code,
                    latency_ms,
                    pipeline,
                    tool_calls,
                    intent,
                    error_category,
                    voice_op,
                    audio_seconds,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

            connection.commit()

    def count_user_requests(self, user_id: str, endpoints: list[str], since_hours: int = 24) -> int:
        """Successful (status < 400) requests by this user to any of `endpoints` in the last `since_hours`."""

        since = (datetime.now(timezone.utc) - timedelta(hours=since_hours)).isoformat()
        placeholders = ",".join("?" for _ in endpoints)

        with self._connect() as connection:

            row = connection.execute(
                f"""
                SELECT COUNT(*) FROM request_logs
                WHERE user_id = ? AND endpoint IN ({placeholders})
                  AND status_code < 400 AND created_at >= ?
                """,
                (user_id, *endpoints, since),
            ).fetchone()

        return int(row[0])

    def record_voice_session(
        self,
        user_id: str | None,
        turns: int,
        interruptions: int,
        session_ms: float,
        stt_ms_p50: float | None = None,
        ttfa_ms_p50: float | None = None,
        turn_ms_p50: float | None = None,
    ) -> None:

        with self._connect() as connection:

            connection.execute(
                """
                INSERT INTO voice_sessions (
                    id, user_id, turns, interruptions, stt_ms_p50,
                    ttfa_ms_p50, turn_ms_p50, session_ms, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    turns,
                    interruptions,
                    stt_ms_p50,
                    ttfa_ms_p50,
                    turn_ms_p50,
                    session_ms,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

            connection.commit()

    def summarize(self, since_hours: int = 24) -> dict:
        """
        One read-only aggregation over `request_logs` (plus a small join
        to `feedback`) for the developer-facing `GET /admin/metrics`
        endpoint and `manage.py metrics`. No dashboard, no charts -- a
        flat JSON summary of what the system has actually been doing.
        """

        since = (datetime.now(timezone.utc) - timedelta(hours=since_hours)).isoformat()

        with self._connect() as connection:

            rows = connection.execute(
                "SELECT * FROM request_logs WHERE created_at >= ? ORDER BY latency_ms",
                (since,),
            ).fetchall()

            feedback_rows = connection.execute(
                """
                SELECT rating, COUNT(*) AS n
                FROM feedback
                WHERE created_at >= ?
                GROUP BY rating
                """,
                (since,),
            ).fetchall() if _table_exists(connection, "feedback") else []

            session_rows = connection.execute(
                "SELECT * FROM voice_sessions WHERE created_at >= ?",
                (since,),
            ).fetchall() if _table_exists(connection, "voice_sessions") else []

        total = len(rows)
        successes = [r for r in rows if r["status_code"] < 400]
        errors = [r for r in rows if r["status_code"] >= 400]

        latencies = [r["latency_ms"] for r in rows]

        by_endpoint: dict[str, int] = {}
        by_pipeline: dict[str, int] = {}
        by_intent: dict[str, int] = {}
        by_error: dict[str, int] = {}

        for r in rows:
            endpoint = _normalize_path(r["endpoint"])
            by_endpoint[endpoint] = by_endpoint.get(endpoint, 0) + 1
            if r["pipeline"]:
                by_pipeline[r["pipeline"]] = by_pipeline.get(r["pipeline"], 0) + 1
            if r["intent"]:
                by_intent[r["intent"]] = by_intent.get(r["intent"], 0) + 1
            if r["error_category"]:
                by_error[r["error_category"]] = by_error.get(r["error_category"], 0) + 1

        ask_rows = [r for r in rows if r["endpoint"] in ("/ask", "/ask/stream")]
        planned_rows = [r for r in ask_rows if (r["pipeline"] or "").endswith("+planner")]

        feedback = {row["rating"]: row["n"] for row in feedback_rows}

        voice_rows = [r for r in rows if r["voice_op"]]
        stt_rows = [r for r in voice_rows if r["voice_op"] == "stt"]
        tts_rows = [r for r in voice_rows if r["voice_op"] == "tts"]
        audio_seconds_total = round(
            sum(r["audio_seconds"] or 0 for r in stt_rows), 1
        )

        session_turns = [r["turns"] for r in session_rows]
        session_ttfa = [r["ttfa_ms_p50"] for r in session_rows if r["ttfa_ms_p50"] is not None]

        return {
            "since_hours": since_hours,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_requests": total,
            "successful_requests": len(successes),
            "error_requests": len(errors),
            "errors_by_category": by_error,
            "latency_ms": {
                "p50": _percentile(latencies, 50),
                "p95": _percentile(latencies, 95),
                "max": max(latencies) if latencies else 0,
            },
            "requests_by_endpoint": by_endpoint,
            "ai_requests_by_pipeline": by_pipeline,
            "ai_requests_by_intent": by_intent,
            "ask_requests": len(ask_rows),
            "planned_ask_requests": len(planned_rows),
            "planner_activation_rate": (
                round(len(planned_rows) / len(ask_rows), 3) if ask_rows else 0.0
            ),
            "feedback": {
                "up": feedback.get("up", 0),
                "down": feedback.get("down", 0),
            },
            "voice": {
                "stt_requests": len(stt_rows),
                "stt_errors": sum(1 for r in stt_rows if r["status_code"] >= 400),
                "stt_latency_ms": {
                    "p50": _percentile([r["latency_ms"] for r in stt_rows], 50),
                    "p95": _percentile([r["latency_ms"] for r in stt_rows], 95),
                },
                "tts_requests": len(tts_rows),
                "tts_errors": sum(1 for r in tts_rows if r["status_code"] >= 400),
                "tts_latency_ms": {
                    "p50": _percentile([r["latency_ms"] for r in tts_rows], 50),
                    "p95": _percentile([r["latency_ms"] for r in tts_rows], 95),
                },
                "total_audio_seconds": audio_seconds_total,
                "sessions": len(session_rows),
                "turns": sum(session_turns),
                "avg_turns_per_session": (
                    round(sum(session_turns) / len(session_rows), 1) if session_rows else 0
                ),
                "total_interruptions": sum(r["interruptions"] for r in session_rows),
                "time_to_first_audio_ms_p50": _percentile(session_ttfa, 50) if session_ttfa else 0,
            },
        }


_ID_SEGMENT = re.compile(r"/(?:[0-9a-fA-F-]{16,}|\d+)(?=/|$)")


def _normalize_path(path: str) -> str:
    """Collapse id-like path segments (chat/memory ids) to ':id' so `requests_by_endpoint` stays low-cardinality."""

    return _ID_SEGMENT.sub("/:id", path)


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:

    row = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name = ?", (name,)
    ).fetchone()

    return row is not None


def _percentile(sorted_or_unsorted: list[int], pct: float) -> int:

    if not sorted_or_unsorted:
        return 0

    values = sorted(sorted_or_unsorted)
    index = min(len(values) - 1, int(round((pct / 100) * (len(values) - 1))))

    return values[index]
