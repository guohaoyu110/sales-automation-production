"""Run the MCP server: python -m src.mcp_server [--transport stdio|streamable-http] [--host H] [--port P]

stdio is the default. The client starts this process and talks to it over stdin and stdout, so
nothing else may write to stdout. streamable-http serves the MCP endpoint at /mcp on the given
host and port.

The data source comes from DATA_SOURCE and BUSINESS_API_URL (src/datasource/factory.py). When
DATA_SOURCE is unset, the server uses mock data. A misconfigured source exits with status 2 and
does not start.
"""

from __future__ import annotations

import argparse
import sys

import anyio
import uvicorn

from src.datasource.factory import DataSourceConfigError, create_data_source_from_env
from src.mcp_server.server import build_server, build_streamable_http_app, run_stdio

TRANSPORTS = ("stdio", "streamable-http")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m src.mcp_server", description="Business tools over MCP.")
    parser.add_argument("--transport", choices=TRANSPORTS, default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="streamable-http only")
    parser.add_argument("--port", type=int, default=8000, help="streamable-http only")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        source = create_data_source_from_env()
    except DataSourceConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        server = build_server(source)
        if args.transport == "stdio":
            anyio.run(run_stdio, server)
        else:
            uvicorn.run(build_streamable_http_app(server), host=args.host, port=args.port, log_level="info")
    finally:
        close = getattr(source, "close", None)
        if callable(close):
            close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
