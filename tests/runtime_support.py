"""Test helpers for the agent runtime.

- ScriptedModel: a fake chat model that returns scripted replies (or raises scripted errors).
  A script item can be a function of (messages, tools, timeout), so a reply can depend on
  earlier tool results.
- FakeClock: a monotonic clock that only moves when a test moves it.
- ToolRecorder: runs the real tool functions over MockDataSource and records the calls.
  It is a test fixture for the runtime. It is not the production tool backend (task 7.2).
"""

import json
from functools import lru_cache
from typing import Any, Callable

from src.datasource.mock import MockDataSource
from src.datasource.protocol import DataSource
from src.runtime.model import ModelReply, ToolCallRequest
from src.runtime.tool_specs import TOOL_SPECS
from src.tools.customer_history import customer_history
from src.tools.fitment import fitment_lookup, install_rules_lookup, modification_lookup
from src.tools.inventory_pricing import inventory_pricing
from src.tools.manuals import manual_search
from src.tools.report_generation import report_generation
from src.tools.sales_analysis import sales_analysis
from src.tools.schemas import ToolResult


@lru_cache(maxsize=1)
def mock_source() -> MockDataSource:
    return MockDataSource()


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def reply(content: str | None = None, tool_calls: list[tuple[str, Any]] | None = None) -> ModelReply:
    """A model reply. Each tool call is (name, arguments). Arguments may be a dict or raw text."""
    calls = []
    for index, (name, args) in enumerate(tool_calls or []):
        text = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
        calls.append(ToolCallRequest(id=f"call_{index}_{name}", name=name, arguments=text))
    return ModelReply(
        content=content,
        tool_calls=tuple(calls),
        response_model="scripted-model",
        prompt_tokens=100,
        completion_tokens=20,
        latency_ms=1.0,
    )


class ScriptedModel:
    model_name = "scripted-model"

    def __init__(self, script: list[Any]) -> None:
        self._script = list(script)
        self.calls: list[dict[str, Any]] = []

    def complete(self, messages, tools, timeout_s):
        self.calls.append({
            "messages": len(messages),
            "tools": [tool["function"]["name"] for tool in tools],
            "timeout_s": timeout_s,
        })
        if not self._script:
            raise AssertionError("scripted model has no reply left for this call")
        step = self._script.pop(0)
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            return step(messages, tools, timeout_s)
        return step


IMPLEMENTATIONS: dict[str, Callable[[DataSource, Any], Any]] = {
    "fitment_lookup": fitment_lookup,
    "install_rules_lookup": install_rules_lookup,
    "modification_lookup": modification_lookup,
    "manual_search": lambda source, request: manual_search(request),
    "inventory_pricing": inventory_pricing,
    "customer_history": customer_history,
    "sales_analysis": sales_analysis,
    "report_generation": lambda source, request: report_generation(request),
}


class ToolRecorder:
    """Runs the real tool implementation for each call. Records every executed call name."""

    def __init__(self, source: DataSource | None = None) -> None:
        self.source = source or mock_source()
        self.calls: list[str] = []

    def __call__(self, name: str, args: dict[str, Any]) -> ToolResult:
        self.calls.append(name)
        adapter, _ = TOOL_SPECS[name]
        request = adapter.validate_python(args)
        return ToolResult.success(name, IMPLEMENTATIONS[name](self.source, request))


def tool_outputs(messages: list[dict[str, Any]], tool_name: str) -> list[dict[str, Any]]:
    """Parsed outputs of tool messages for one tool, in order. Reads the conversation the model sees."""
    names_by_id = {}
    for message in messages:
        for call in message.get("tool_calls") or []:
            names_by_id[call["id"]] = call["function"]["name"]
    outputs = []
    for message in messages:
        if message.get("role") == "tool" and names_by_id.get(message.get("tool_call_id")) == tool_name:
            outputs.append(json.loads(message["content"]))
    return outputs
