"""In-process tool backend for the agent runtime.

InProcessToolBackend runs the 8 business tools in this process over a DataSource. It is the
"local" backend. Its call signature is ToolBackend.call(name, args, timeout_s) -> ToolResult, the
same as MCPBackend (src/runtime/mcp_backend.py). The backend is chosen by TOOL_BACKEND
(src/runtime/tool_backend.py).

The per-call timeout (10 s) is enforced by the subgraph, which runs each call in a worker
thread. timeout_s is accepted for the protocol and is not used here. The tool allowlist is
enforced by the subgraph for each task type, not by this backend.
"""

from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from src.datasource.protocol import DataSource
from src.runtime.subgraph import ToolInvoker
from src.runtime.tool_specs import TOOL_SPECS
from src.tools.customer_history import customer_history
from src.tools.fitment import fitment_lookup, install_rules_lookup, modification_lookup
from src.tools.inventory_pricing import inventory_pricing
from src.tools.manuals import manual_search
from src.tools.report_generation import report_generation
from src.tools.sales_analysis import sales_analysis
from src.tools.schemas import ToolResult
from src.tracing.redact import scrub_error

IMPLEMENTATIONS: dict[str, Callable[[DataSource, Any], BaseModel]] = {
    "fitment_lookup": fitment_lookup,
    "install_rules_lookup": install_rules_lookup,
    "modification_lookup": modification_lookup,
    "manual_search": lambda source, request: manual_search(request),
    "inventory_pricing": inventory_pricing,
    "customer_history": customer_history,
    "sales_analysis": sales_analysis,
    "report_generation": lambda source, request: report_generation(request),
}


class InProcessToolBackend:
    def __init__(self, source: DataSource) -> None:
        self._source = source

    def close(self) -> None:
        """Nothing to release here. Present so this backend has the same close() as MCPBackend."""

    def call(self, name: str, args: dict[str, Any], timeout_s: float) -> ToolResult:
        if name not in IMPLEMENTATIONS:
            return ToolResult.failure(name, "ToolNotFound", f"unknown tool {name}")
        adapter, _ = TOOL_SPECS[name]
        try:
            request = adapter.validate_python(args)
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(part) for part in error['loc']) or 'arguments'}: {error['msg']}"
                for error in exc.errors()[:5]
            )
            return ToolResult.failure(name, "ValidationError", details)
        try:
            output = IMPLEMENTATIONS[name](self._source, request)
        except Exception as exc:  # a tool or data source failure is reported to the model, not raised
            return ToolResult.failure(name, type(exc).__name__, scrub_error(str(exc))[:200])
        return ToolResult.success(name, output)


def as_invoker(backend: InProcessToolBackend, timeout_s: float) -> ToolInvoker:
    """Adapt a backend to the (name, args) callable the subgraph expects."""

    def invoke(name: str, args: dict[str, Any]) -> ToolResult:
        return backend.call(name, args, timeout_s)

    return invoke
