"""MCPBackend: the MCP client behind the ToolBackend interface (requirements 4.4 and 5.2, task 7.2).

The workflow is synchronous and the MCP Python SDK is asynchronous. Each MCPBackend therefore
runs its own asyncio event loop on one daemon thread. Calls from any thread are submitted to that
loop and wait for the result. The loop thread also owns the connection, so the SDK's task groups
are entered and exited in the same task.

Each backend instance keeps one ClientSession open. The session is created on the first call, or
on the next call after a failed connection, and it is closed by close(). Calls do not start a new
process or connection each time.

Connection rule:
- MCP_SERVER_URL set: streamable-http to that URL. The value is the full endpoint, for example
  http://127.0.0.1:8000/mcp.
- MCP_SERVER_URL unset or empty: stdio. The backend starts `python -m src.mcp_server` as a child
  process from the project root and ends it when the backend is closed.

call() does not raise. A timeout, a connection failure or a transport failure returns a failed
ToolResult with an error_type, so the agent subgraph can count the call. A tool-level error from
the server, such as invalid arguments, is returned as the server sent it.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import sys
import threading
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mcp.types as types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from pydantic import ValidationError

from src.tools.schemas import ToolResult
from src.tracing.redact import scrub_error

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STDIO_ARGS = ("-m", "src.mcp_server")
# Variables the stdio child needs to use the same data source as the parent. The MCP SDK starts the
# child with a minimal environment, so these must be passed explicitly.
FORWARDED_ENV = ("DATA_SOURCE", "BUSINESS_API_URL")
# Extra time the caller waits for the loop beyond timeout_s. The loop enforces the timeout itself.
WAIT_MARGIN_S = 2.0
CLOSE_TIMEOUT_S = 10.0


@dataclass(eq=False)
class _Connection:
    """One session attempt. `ready` resolves to the ClientSession, or fails with the connection error."""

    ready: asyncio.Future
    stop: asyncio.Event
    task: asyncio.Task | None = None


@asynccontextmanager
async def _http_streams(url: str) -> AsyncIterator[tuple[Any, Any]]:
    async with streamable_http_client(url) as (read, write, _get_session_id):
        yield read, write


class MCPBackend:
    """ToolBackend over MCP. Use it as a context manager, or call close() when done."""

    def __init__(self, url: str | None = None, *, forwarded_env: Mapping[str, str] | None = None) -> None:
        self._url = (url or "").strip() or None
        self._forwarded_env = dict(forwarded_env or {})
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-client-loop", daemon=True)
        self._thread.start()
        self._connection: _Connection | None = None
        self._closed = False
        self._close_lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "MCPBackend":
        """MCP_SERVER_URL selects streamable-http. Without it the backend uses stdio."""
        url = os.getenv("MCP_SERVER_URL", "").strip() or None
        forwarded = {name: os.environ[name] for name in FORWARDED_ENV if name in os.environ}
        return cls(url, forwarded_env=forwarded)

    @property
    def transport(self) -> str:
        return "streamable-http" if self._url else "stdio"

    def call(self, name: str, args: dict[str, Any], timeout_s: float) -> ToolResult:
        if self._closed:
            return ToolResult.failure(name, "BackendClosed", "the MCP backend is closed")
        try:
            future = asyncio.run_coroutine_threadsafe(self._run_call(name, dict(args), timeout_s), self._loop)
        except RuntimeError:
            return ToolResult.failure(name, "BackendClosed", "the MCP backend is closed")
        try:
            return future.result(timeout=timeout_s + WAIT_MARGIN_S)
        except concurrent.futures.TimeoutError:
            future.cancel()
            return ToolResult.failure(name, "ToolTimeout", f"no result within {timeout_s:.1f}s")
        except Exception as exc:  # the loop itself failed; the run continues with an error result
            return ToolResult.failure(name, "McpTransportError", describe_error(exc))

    def close(self) -> None:
        """End the session and the child process, then stop the loop thread. Safe to call twice."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        try:
            asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop).result(timeout=CLOSE_TIMEOUT_S * 3)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=CLOSE_TIMEOUT_S)
            if not self._thread.is_alive():
                self._loop.close()

    def __enter__(self) -> "MCPBackend":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # The methods below run on the loop thread only.

    async def _run_call(self, name: str, args: dict[str, Any], timeout_s: float) -> ToolResult:
        try:
            return await asyncio.wait_for(self._call_once(name, args), timeout=timeout_s)
        except asyncio.TimeoutError:
            return ToolResult.failure(name, "ToolTimeout", f"no result within {timeout_s:.1f}s")
        except McpError as exc:
            return ToolResult.failure(name, "McpProtocolError", describe_error(exc))
        except Exception as exc:
            return ToolResult.failure(name, "McpTransportError", describe_error(exc))

    async def _call_once(self, name: str, args: dict[str, Any]) -> ToolResult:
        conn = self._connection or self._start_connection()
        try:
            session = await asyncio.shield(conn.ready)
            result = await session.call_tool(name, args)
        except McpError:
            raise
        except Exception:
            # A transport failure ends this connection. The next call starts a new one.
            self._discard(conn)
            raise
        return tool_result_from_mcp(name, result)

    def _start_connection(self) -> _Connection:
        conn = _Connection(ready=asyncio.get_running_loop().create_future(), stop=asyncio.Event())
        conn.task = asyncio.get_running_loop().create_task(self._supervise(conn))
        self._connection = conn
        return conn

    def _discard(self, conn: _Connection) -> None:
        if self._connection is conn:
            self._connection = None
        if conn.task is not None and not conn.task.done():
            conn.task.cancel()

    async def _supervise(self, conn: _Connection) -> None:
        """Own the transport and the session in one task. The session stays open until `stop` is set."""
        try:
            async with self._open_streams() as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    if not conn.ready.done():
                        conn.ready.set_result(session)
                    await conn.stop.wait()
        except asyncio.CancelledError:
            if not conn.ready.done():
                conn.ready.cancel()
            raise
        except Exception as exc:
            # Before ready: the connection failed and the caller gets this error.
            # After ready: the session ended. The error is handled by the call that next uses it.
            if not conn.ready.done():
                conn.ready.set_exception(exc)
        finally:
            if self._connection is conn:
                self._connection = None

    def _open_streams(self):
        if self._url is not None:
            return _http_streams(self._url)
        params = StdioServerParameters(
            command=sys.executable,
            args=list(STDIO_ARGS),
            env=dict(self._forwarded_env),
            cwd=PROJECT_ROOT,
        )
        return stdio_client(params)

    async def _shutdown(self) -> None:
        conn, self._connection = self._connection, None
        if conn is not None and conn.task is not None:
            if conn.ready.done():
                conn.stop.set()  # the session exits its context managers and the child process ends
            else:
                conn.task.cancel()  # still connecting: nothing to stop cleanly
            _, pending = await asyncio.wait({conn.task}, timeout=CLOSE_TIMEOUT_S)
            if pending:
                conn.task.cancel()
                await asyncio.wait({conn.task}, timeout=CLOSE_TIMEOUT_S)
        current = asyncio.current_task()
        leftovers = [task for task in asyncio.all_tasks() if task is not current]
        for task in leftovers:
            task.cancel()
        if leftovers:
            await asyncio.wait(leftovers, timeout=CLOSE_TIMEOUT_S)


def describe_error(exc: BaseException) -> str:
    """'Type: message' for the first real error. Task groups wrap errors in an ExceptionGroup, which is unwrapped here."""
    leaves = _leaf_exceptions(exc)
    first = leaves[0] if leaves else exc
    return f"{type(first).__name__}: {scrub_error(str(first))[:200]}"


def _leaf_exceptions(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        return [leaf for sub in exc.exceptions for leaf in _leaf_exceptions(sub)]
    return [exc]


def tool_result_from_mcp(name: str, result: types.CallToolResult) -> ToolResult:
    """Turn the server's CallToolResult into the ToolResult the local backend returns.

    The server puts one JSON-serialized ToolResult in a single text item. Anything else is a
    protocol error. A ToolResult whose ok flag disagrees with isError is also treated as invalid.
    """
    if len(result.content) != 1 or not isinstance(result.content[0], types.TextContent):
        return ToolResult.failure(name, "InvalidToolResult", "server result does not hold one text item")
    try:
        parsed = ToolResult.model_validate_json(result.content[0].text)
    except ValidationError:
        return ToolResult.failure(name, "InvalidToolResult", "server result is not a ToolResult")
    if parsed.ok == result.isError:
        return ToolResult.failure(name, "InvalidToolResult", "server result and isError flag disagree")
    return parsed
