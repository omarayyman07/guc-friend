"""
Structured types at the tool-invocation boundary. Individual Tool
subclasses keep their existing execute(**kwargs) -> dict contract
unchanged (see base.py) -- these models exist at the ToolRegistry
boundary, where a plain dict gets translated into something
consistently shaped regardless of which tool produced it.
"""

from pydantic import BaseModel, Field


class ToolDefinition(BaseModel):
    """Static, introspectable metadata about a registered tool."""

    name: str
    description: str
    requires_llm: bool
    deterministic: bool
    citable: bool
    timeout_seconds: float | None = None


class ToolRequest(BaseModel):
    """One invocation request handed to the registry."""

    tool_name: str
    arguments: dict = Field(default_factory=dict)
    request_id: str | None = None
    log_extra: dict = Field(default_factory=dict)

    model_config = {"arbitrary_types_allowed": True}


class ToolResult(BaseModel):
    """
    Uniform result shape for any tool invocation, regardless of which
    tool ran or whether it succeeded. `result` is intentionally
    untyped -- each tool's result shape differs (a list of documents,
    a MemoryContext, a number) and forcing one schema across them would
    be the wrong kind of structure here.
    """

    tool_name: str
    success: bool
    result: object = None
    error: str | None = None
    metadata: dict = Field(default_factory=dict)
    execution_time_ms: int = 0

    model_config = {"arbitrary_types_allowed": True}
