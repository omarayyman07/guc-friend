from abc import ABC, abstractmethod


class Tool(ABC):
    """
    Minimal tool interface: a name, a description, and execute().
    Registration/allowlisting/observability live one layer up in
    ToolRegistry (app/ai/tools/registry.py) -- a tool itself only needs
    to know how to do its one job.

    The metadata attributes below have sensible defaults so existing
    subclasses don't need to change unless a value doesn't apply to
    them (e.g. a future tool that genuinely does call an LLM).
    """

    name: str
    description: str

    # Does execute() itself make an LLM call? (Answer generation from
    # a tool's result happens separately, in the orchestrator -- this
    # is about the tool's own execution.)
    requires_llm: bool = False
    # Same inputs (+ stored state) always produce the same output --
    # no sampling/randomness in the tool's own execution.
    deterministic: bool = True
    # Can this tool's result be surfaced to the user as a citable
    # source (like a document or a calculation), as opposed to context
    # that only informs the answer's wording (like a memory)?
    citable: bool = True
    # Optional per-tool override of TOOL_TIMEOUT_SECONDS; None means
    # "use the default".
    timeout_seconds: float | None = None

    @abstractmethod
    def execute(self, **kwargs) -> dict:
        """
        Returns {"success": bool, "result": ..., "error": str | None}.
        Never raises -- a tool failure is a normal, handleable result,
        not an exception the caller has to catch.
        """
        raise NotImplementedError
