"""
SPIKE（任务 0.4）：用 MCP Python SDK 启动示例工具服务，验证 stdio 与 HTTP（streamable-http）两种传输。

SSE 传输在 MCP 规范中已被 streamable-http 取代，本脚本不测试 SSE。

用法（驱动模式，会依次测试两种传输）：
    <python with mcp installed> spikes/mcp_transport_spike.py

服务模式（由驱动脚本启动，也可手动运行）：
    python spikes/mcp_transport_spike.py serve-stdio
    python spikes/mcp_transport_spike.py serve-http <port>
"""

import asyncio
import json
import socket
import subprocess
import sys
import tempfile
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client
from mcp.server.fastmcp import FastMCP

SELF = __file__


def build_server(host: str = "127.0.0.1", port: int = 8000) -> FastMCP:
    server = FastMCP("sample-tools", host=host, port=port)

    @server.tool()
    def add(a: int, b: int) -> int:
        """两个整数相加，用于验证工具调用。"""
        return a + b

    @server.tool()
    def fitment_lookup_sample(make: str, model: str, year: int) -> dict:
        """示例：查询车型适配（固定返回，仅用于传输验证）。"""
        return {"make": make, "model": model, "year": year, "fits": True}

    return server


async def exercise(session: ClientSession) -> dict:
    await session.initialize()
    listed = await session.list_tools()
    names = sorted(t.name for t in listed.tools)
    ok_call = await session.call_tool("add", {"a": 2, "b": 3})
    bad_call = await session.call_tool("add", {"a": "not-an-int", "b": 3})
    fit_call = await session.call_tool("fitment_lookup_sample", {"make": "toyota", "model": "fj40", "year": 1978})
    return {
        "tools": names,
        "add_text": ok_call.content[0].text if ok_call.content else None,
        "add_isError": ok_call.isError,
        "bad_args_isError": bad_call.isError,
        "bad_args_text": (bad_call.content[0].text[:160] if bad_call.content else None),
        "fitment_text": fit_call.content[0].text if fit_call.content else None,
    }


async def check_stdio() -> dict:
    params = StdioServerParameters(command=sys.executable, args=[SELF, "serve-stdio"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            return await exercise(session)


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


async def check_http(port: int) -> dict:
    log = tempfile.NamedTemporaryFile(prefix="mcp_http_server_", suffix=".log", delete=False)
    proc = subprocess.Popen(
        [sys.executable, SELF, "serve-http", str(port)],
        stdout=subprocess.DEVNULL, stderr=log,
    )
    try:
        deadline = time.monotonic() + 20
        while not port_open(port):
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(f"HTTP server did not start, see {log.name}")
            time.sleep(0.2)
        url = f"http://127.0.0.1:{port}/mcp"
        async with streamablehttp_client(url) as (read, write, _get_session_id):
            async with ClientSession(read, write) as session:
                return await exercise(session)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def main():
    results = {}
    failures = []

    try:
        results["stdio"] = asyncio.run(check_stdio())
        r = results["stdio"]
        if r["tools"] != ["add", "fitment_lookup_sample"] or r["add_text"] != "5" or r["add_isError"]:
            failures.append("stdio: unexpected tool list or add result")
        if not r["bad_args_isError"]:
            failures.append("stdio: invalid arguments were not rejected")
    except Exception as e:  # noqa: BLE001 - 记录实际错误
        results["stdio"] = {"error": f"{type(e).__name__}: {e}"}
        failures.append("stdio: exception")

    try:
        results["http"] = asyncio.run(check_http(port=8765))
        r = results["http"]
        if r["tools"] != ["add", "fitment_lookup_sample"] or r["add_text"] != "5" or r["add_isError"]:
            failures.append("http: unexpected tool list or add result")
        if not r["bad_args_isError"]:
            failures.append("http: invalid arguments were not rejected")
    except Exception as e:  # noqa: BLE001 - 记录实际错误
        results["http"] = {"error": f"{type(e).__name__}: {e}"}
        failures.append("http: exception")

    print(json.dumps(results, ensure_ascii=False, indent=2))
    print("\nRESULT:", "ALL PASS" if not failures else f"FAILURES: {failures}")
    raise SystemExit(0 if not failures else 1)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "serve-stdio":
        build_server().run("stdio")
    elif len(sys.argv) == 3 and sys.argv[1] == "serve-http":
        build_server(host="127.0.0.1", port=int(sys.argv[2])).run("streamable-http")
    else:
        main()
