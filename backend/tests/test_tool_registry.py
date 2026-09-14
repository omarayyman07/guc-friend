"""
Pure unit tests for the tool contract/registry -- no network, no LLM.
Uses small purpose-built test doubles alongside the real CalculatorTool
(deterministic, local, safe to exercise directly) so the registry's own
machinery (allowlisting, budget, timeout, metadata passthrough) is
tested independently of any one tool's business logic.
"""

import time

import pytest

from app.ai.tools.base import Tool
from app.ai.tools.calculator import CalculatorTool
from app.ai.tools.models import ToolRequest
from app.ai.tools.registry import ToolCallBudget, ToolRegistry


class _EchoTool(Tool):
    name = "echo"
    description = "Returns whatever text it was given, with an extra metadata field."

    def execute(self, **kwargs) -> dict:
        return {"success": True, "result": kwargs.get("text"), "error": None, "extra_field": "sidecar"}


class _AlwaysFailsTool(Tool):
    name = "always_fails"
    description = "Deterministically fails."

    def execute(self, **kwargs) -> dict:
        return {"success": False, "result": None, "error": "simulated failure"}


class _RaisesTool(Tool):
    name = "raises"
    description = "Raises instead of returning a failure dict."

    def execute(self, **kwargs) -> dict:
        raise RuntimeError("boom")


class _SlowTool(Tool):
    name = "slow"
    description = "Sleeps longer than the configured timeout."
    timeout_seconds = 0.2

    def execute(self, **kwargs) -> dict:
        time.sleep(2)
        return {"success": True, "result": "too late", "error": None}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    reg.register(_EchoTool())
    reg.register(_AlwaysFailsTool())
    reg.register(_RaisesTool())
    reg.register(_SlowTool())
    reg.register(CalculatorTool())
    return reg


def test_valid_tool_executes_successfully(registry):
    result = registry.execute(ToolRequest(tool_name="echo", arguments={"text": "hello"}))

    assert result.success is True
    assert result.result == "hello"
    assert result.tool_name == "echo"


def test_tool_extra_dict_keys_preserved_in_metadata(registry):
    result = registry.execute(ToolRequest(tool_name="echo", arguments={"text": "hi"}))

    assert result.metadata.get("extra_field") == "sidecar"


def test_tool_returning_failure_dict_is_reported_as_failure(registry):
    result = registry.execute(ToolRequest(tool_name="always_fails", arguments={}))

    assert result.success is False
    assert result.error == "simulated failure"


def test_tool_raising_an_exception_is_caught_as_a_failure(registry):
    """A tool must never be able to crash the caller -- an unhandled exception becomes a failed ToolResult."""

    result = registry.execute(ToolRequest(tool_name="raises", arguments={}))

    assert result.success is False
    assert "boom" in result.error


def test_unregistered_tool_name_is_rejected_without_executing_anything(registry):
    """The actual security boundary: an arbitrary/unregistered name never runs."""

    result = registry.execute(ToolRequest(tool_name="shell_exec", arguments={"command": "rm -rf /"}))

    assert result.success is False
    assert "Unknown tool" in result.error


def test_registry_rejects_duplicate_registration():
    reg = ToolRegistry()
    reg.register(_EchoTool())

    with pytest.raises(ValueError):
        reg.register(_EchoTool())


def test_registry_get_and_list(registry):
    assert registry.get("echo") is not None
    assert registry.get("does-not-exist") is None

    names = {definition.name for definition in registry.list_tools()}
    assert "echo" in names
    assert "calculator" in names


def test_calculator_through_the_registry_preserves_existing_behavior(registry):
    """The registry wraps CalculatorTool without changing its own logic at all."""

    result = registry.execute(ToolRequest(tool_name="calculator", arguments={"text": "What is 30% of 1400?"}))

    assert result.success is True
    assert result.result == 420.0
    assert result.metadata.get("expression") == "1400 * 30 / 100"


def test_tool_timeout_returns_a_failure_without_hanging(registry):
    start = time.monotonic()
    result = registry.execute(ToolRequest(tool_name="slow", arguments={}))
    elapsed = time.monotonic() - start

    assert result.success is False
    assert "timed out" in result.error.lower()
    assert elapsed < 1.5  # well under the tool's own 2s sleep


def test_tools_disabled_blocks_every_execution(registry, monkeypatch):
    import app.ai.tools.registry as registry_module

    monkeypatch.setattr(registry_module, "TOOLS_ENABLED", False)

    result = registry.execute(ToolRequest(tool_name="echo", arguments={"text": "hi"}))

    assert result.success is False
    assert "disabled" in result.error.lower()


def test_budget_blocks_calls_beyond_the_max():
    budget = ToolCallBudget(max_calls=2)

    assert budget.check_and_record("echo", {"text": "a"}) is None
    assert budget.check_and_record("echo", {"text": "b"}) is None
    assert budget.check_and_record("echo", {"text": "c"}) is not None


def test_budget_blocks_identical_repeated_calls():
    budget = ToolCallBudget(max_calls=10)

    assert budget.check_and_record("echo", {"text": "same"}) is None
    assert budget.check_and_record("echo", {"text": "same"}) is not None
    # A genuinely different call is still allowed.
    assert budget.check_and_record("echo", {"text": "different"}) is None


def test_registry_execute_honors_budget(registry):
    budget = ToolCallBudget(max_calls=1)

    first = registry.execute(ToolRequest(tool_name="echo", arguments={"text": "a"}), budget=budget)
    second = registry.execute(ToolRequest(tool_name="echo", arguments={"text": "b"}), budget=budget)

    assert first.success is True
    assert second.success is False
    assert "budget" in second.error.lower()
