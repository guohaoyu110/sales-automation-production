"""MCP server for the 8 business tools (requirement 5.1, task 7.1).

The server does not define its own tools. It reuses the local tool path, so the two cannot drift:
- Names, descriptions and input schemas come from TOOL_SPECS (src/runtime/tool_specs.py). Each
  input schema is generated from the tool's Pydantic input model.
- Calls run through InProcessToolBackend (src/runtime/tool_invoker.py). Its result is the same
  ToolResult the local backend returns, serialized as JSON in the text content. Invalid
  arguments return ok=false with error_type, and the MCP result is flagged isError. They do
  not raise.
- The data source is passed in. The CLI builds it with create_data_source_from_env(), so the
  server never reads mock JSON paths itself.

The lowlevel Server API is used rather than FastMCP. FastMCP derives each input schema from a
function signature, which would not match the Pydantic models exactly.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any

import mcp.types as types
from anyio import to_thread
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from src.datasource.protocol import DataSource
from src.runtime.tool_invoker import InProcessToolBackend
from src.runtime.tool_specs import TOOL_SPECS
from src.tools.schemas import ToolResult

SERVER_NAME = "restomod-business-tools"
STREAMABLE_HTTP_PATH = "/mcp"
# Requirement 2.3: a single tool call takes at most 10 seconds.
TOOL_TIMEOUT_S = 10.0


def input_schema(name: str) -> dict[str, Any]:
    """JSON Schema for one tool's arguments, generated from its Pydantic input model.

    The root "title" is removed, as in the local OpenAI tool definition. MCP needs an object at
    the root. The report_generation schema is a discriminated union with no root "type", so
    "type": "object" is added in that case.
    """
    adapter, _ = TOOL_SPECS[name]
    schema = adapter.json_schema()
    schema.pop("title", None)
    schema.setdefault("type", "object")
    return schema


def tool_definitions() -> list[types.Tool]:
    return [
        types.Tool(name=name, description=description, inputSchema=input_schema(name))
        for name, (_, description) in TOOL_SPECS.items()
    ]


def result_text(result: ToolResult) -> str:
    return json.dumps(result.model_dump(mode="json"), ensure_ascii=False)


def build_server(source: DataSource) -> Server:
    """Create the MCP server. The caller decides the transport and runs it."""
    backend = InProcessToolBackend(source)
    server: Server = Server(SERVER_NAME)

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return tool_definitions()

    # Validation happens in the backend, so an invalid call gets the same ToolResult as the local
    # tool. With validate_input left on, the SDK would check the schema first and return a
    # different error text.
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        # The HTTP data source blocks on network I/O, so the call runs in a worker thread.
        result = await to_thread.run_sync(backend.call, name, arguments, TOOL_TIMEOUT_S)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=result_text(result))],
            isError=not result.ok,
        )

    return server


async def run_stdio(server: Server) -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


class _StreamableHTTPEndpoint:
    """ASGI endpoint that hands each request to the session manager, as FastMCP does."""

    def __init__(self, manager: StreamableHTTPSessionManager) -> None:
        self._manager = manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._manager.handle_request(scope, receive, send)


def build_streamable_http_app(server: Server) -> Starlette:
    """ASGI app that serves the MCP endpoint at STREAMABLE_HTTP_PATH.

    The session manager runs for the app's lifetime. Create a new app for each server start,
    because a session manager cannot be restarted.
    """
    manager = StreamableHTTPSessionManager(app=server)

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async with manager.run():
            yield

    return Starlette(
        routes=[Route(STREAMABLE_HTTP_PATH, endpoint=_StreamableHTTPEndpoint(manager))],
        lifespan=lifespan,
    )
