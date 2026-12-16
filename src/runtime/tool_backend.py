"""Choose the tool backend from configuration (requirement 4.4, task 7.2).

TOOL_BACKEND selects the backend:
- local (the default when unset or empty): InProcessToolBackend over the DATA_SOURCE data source.
- mcp: MCPBackend. MCP_SERVER_URL selects streamable-http. When it is unset, MCPBackend
  starts `python -m src.mcp_server` over stdio.

Any other value raises ToolBackendConfigError. Nothing falls back to another backend silently.

Both backends have the same call(name, args, timeout_s) -> ToolResult method. The agent subgraph
uses only that method, so it does not know which backend it has.
"""

import atexit
import os
import threading
from typing import Any, Protocol

from dotenv import load_dotenv

from src.datasource.factory import create_data_source_from_env
from src.runtime.mcp_backend import MCPBackend
from src.runtime.tool_invoker import InProcessToolBackend
from src.tools.schemas import ToolResult

TOOL_BACKEND_MODES = ("local", "mcp")


class ToolBackendConfigError(RuntimeError):
    """TOOL_BACKEND is not a known value. The message names the setting and the allowed values."""


class ToolBackend(Protocol):
    def call(self, name: str, args: dict[str, Any], timeout_s: float) -> ToolResult: ...

    def close(self) -> None: ...


def tool_backend_mode(raw: str | None) -> str:
    """Normalize TOOL_BACKEND. Unset and empty mean local. Any other unknown value is an error."""
    chosen = (raw or "").strip().lower() or "local"
    if chosen not in TOOL_BACKEND_MODES:
        raise ToolBackendConfigError(
            f"TOOL_BACKEND must be one of {', '.join(TOOL_BACKEND_MODES)}, got {chosen!r}"
        )
    return chosen


def check_tool_backend_config() -> str:
    """Validate TOOL_BACKEND from the environment and .env. Returns the mode. Builds nothing."""
    load_dotenv()
    return tool_backend_mode(os.getenv("TOOL_BACKEND"))


def create_tool_backend_from_env() -> ToolBackend:
    """Build the backend named by TOOL_BACKEND. Raises ToolBackendConfigError for an unknown value."""
    mode = check_tool_backend_config()
    if mode == "mcp":
        return MCPBackend.from_env()
    return InProcessToolBackend(create_data_source_from_env())


_shared_lock = threading.Lock()
_shared: tuple[tuple[str | None, ...], ToolBackend] | None = None


def _config_key() -> tuple[str | None, ...]:
    return tuple(os.getenv(name) for name in ("TOOL_BACKEND", "MCP_SERVER_URL", "DATA_SOURCE", "BUSINESS_API_URL"))


def shared_tool_backend() -> ToolBackend:
    """The backend the workflow uses. One instance is reused for every run.

    An MCP backend keeps a session or a child process, so a new one per run would start a process
    per inquiry. When the configuration changes, the old backend is closed and a new one is built.
    """
    global _shared
    load_dotenv()
    key = _config_key()
    with _shared_lock:
        if _shared is not None and _shared[0] == key:
            return _shared[1]
        if _shared is not None:
            _shared[1].close()
            _shared = None
        backend = create_tool_backend_from_env()
        _shared = (key, backend)
        return backend


def close_shared_tool_backend() -> None:
    """Close the shared backend, ending its MCP session and child process if it has one."""
    global _shared
    with _shared_lock:
        if _shared is not None:
            _shared[1].close()
            _shared = None


atexit.register(close_shared_tool_backend)
