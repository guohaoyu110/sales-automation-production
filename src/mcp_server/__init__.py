"""MCP server that exposes the 8 business tools. See server.py. Run with `python -m src.mcp_server`."""

from src.mcp_server.server import SERVER_NAME, build_server, tool_definitions

__all__ = ["SERVER_NAME", "build_server", "tool_definitions"]
