"""
The one place a tool is allowed to execute from. Registers tools by
name (arbitrary/unregistered names are rejected before anything runs
-- the actual security boundary), enforces a per-request call budget,
runs every tool under a wall-clock timeout, and logs a uniform
tool_started/tool_completed/tool_failed event trio for any tool,
present or future, without each tool needing its own logging.
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError

from .base import Tool
from .models import ToolDefinition, ToolRequest, ToolResult
from ..models import Intent
from ...config import MAX_TOOL_CALLS_PER_REQUEST, TOOL_TIMEOUT_SECONDS, TOOLS_ENABLED
from ...observability.logging import get_logger

logger = get_logger("tools")

# A small, persistent pool -- reused across calls rather than spawning
# a thread per tool execution. Sized modestly; this is a local,
# single-instance app, not a high-concurrency service.
_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tool")


def _stable_signature(arguments: dict) -> str:
    """
    A stable, order-independent fingerprint of a tool call's arguments,
    used to detect an identical call repeated within one request.
    default=str handles anything not natively JSON-serializable (e.g.
    an Intent enum) without needing to know every tool's argument types.
    """

    def _coerce(value):
        if isinstance(value, Intent):
            return value.value
        return str(value)

    try:
        return json.dumps(arguments, sort_keys=True, default=_coerce)
    except TypeError:
        return str(sorted(arguments.items(), key=lambda pair: pair[0]))


class ToolCallBudget:
    """
    Per-request tool-call safety net -- created fresh for each request
    (the orchestrator is a shared singleton, so this can never live on
    self). Today's pipelines make at most 2 tool calls per request, far
    under any sane default; this exists for future multi-step
    workflows, not because current flows need it.
    """

    def __init__(self, max_calls: int = MAX_TOOL_CALLS_PER_REQUEST):
        self.max_calls = max_calls
        self.calls_made = 0
        self._seen_signatures: set[str] = set()

    def check_and_record(self, tool_name: str, arguments: dict) -> str | None:
        """Returns a rejection reason if the call should be blocked; records it and returns None if allowed."""

        if self.calls_made >= self.max_calls:
            return f"Tool call budget exceeded ({self.max_calls} calls per request)."

        signature = f"{tool_name}:{_stable_signature(arguments)}"

        if signature in self._seen_signatures:
            return "Duplicate tool call blocked (identical call already made this request)."

        self._seen_signatures.add(signature)
        self.calls_made += 1

        return None


class ToolRegistry:

    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:

        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered.")

        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list_tools(self) -> list[ToolDefinition]:

        return [
            ToolDefinition(
                name=tool.name,
                description=tool.description,
                requires_llm=tool.requires_llm,
                deterministic=tool.deterministic,
                citable=tool.citable,
                timeout_seconds=tool.timeout_seconds,
            )
            for tool in self._tools.values()
        ]

    def execute(self, request: ToolRequest, budget: ToolCallBudget | None = None) -> ToolResult:
        """
        The only path by which a tool runs. Never raises -- any failure
        (unknown tool, disabled, over budget, timeout, or an exception
        inside the tool itself) comes back as a ToolResult with
        success=False, so a tool failure can never crash the request.
        """

        log_extra = {**request.log_extra, "request_id": request.request_id, "tool_name": request.tool_name}

        if not TOOLS_ENABLED:
            logger.info("tool_failed", extra={**log_extra, "reason": "tools_disabled"})
            return ToolResult(tool_name=request.tool_name, success=False, error="Tools are disabled.")

        tool = self._tools.get(request.tool_name)

        if tool is None:
            # This is the actual allowlist: a name that was never
            # registered can never execute, regardless of where it
            # came from.
            logger.error("tool_failed", extra={**log_extra, "reason": "unknown_tool"})
            return ToolResult(tool_name=request.tool_name, success=False, error=f"Unknown tool: {request.tool_name}")

        if budget is not None:

            rejection = budget.check_and_record(request.tool_name, request.arguments)

            if rejection is not None:
                logger.error("tool_failed", extra={**log_extra, "reason": "budget"})
                return ToolResult(tool_name=request.tool_name, success=False, error=rejection)

        timeout_seconds = tool.timeout_seconds or TOOL_TIMEOUT_SECONDS

        logger.info("tool_started", extra=log_extra)
        start = time.monotonic()

        try:
            future = _EXECUTOR.submit(tool.execute, **request.arguments)
            outcome = future.result(timeout=timeout_seconds)
        except FutureTimeoutError:

            duration_ms = round((time.monotonic() - start) * 1000)
            logger.error("tool_failed", extra={**log_extra, "reason": "timeout", "duration_ms": duration_ms})

            return ToolResult(
                tool_name=request.tool_name,
                success=False,
                error=f"Tool '{request.tool_name}' timed out after {timeout_seconds}s.",
                execution_time_ms=duration_ms,
            )
        except Exception as error:

            duration_ms = round((time.monotonic() - start) * 1000)
            logger.error("tool_failed", extra={**log_extra, "reason": "exception", "duration_ms": duration_ms, "error": str(error)})

            return ToolResult(
                tool_name=request.tool_name,
                success=False,
                error=str(error),
                execution_time_ms=duration_ms,
            )

        duration_ms = round((time.monotonic() - start) * 1000)

        logger.info(
            "tool_completed",
            extra={**log_extra, "success": outcome.get("success", False), "duration_ms": duration_ms},
        )

        # Tools don't all shape their dict the same way -- knowledge_search
        # nests its payload under "result", calculator puts an extra
        # sibling key ("expression") alongside it. Rather than special-
        # casing individual tools here, anything beyond the standard
        # success/result/error trio is preserved in metadata generically.
        extra_keys = {key: value for key, value in outcome.items() if key not in {"success", "result", "error"}}

        return ToolResult(
            tool_name=request.tool_name,
            success=bool(outcome.get("success", False)),
            result=outcome.get("result"),
            error=outcome.get("error"),
            metadata=extra_keys,
            execution_time_ms=duration_ms,
        )
