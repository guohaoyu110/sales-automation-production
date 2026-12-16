"""MCPBackend: MCP client over stdio and streamable-http (requirements 4.4 and 5.2, task 7.2).

Validates: Requirements 4.4, 5.2

The stdio tests start the real server with `python -m src.mcp_server`. The streamable-http test
serves the same app on a background thread. Calls are compared with the local backend on the same
mock data, so the ToolResult is the same object shape for both.
"""

import os
import signal
import socket

import pytest

from live_server import run_app_in_thread
from process_support import child_pids, wait_until_dead, wait_until_gone
from src.datasource.factory import create_data_source
from src.datasource.mock import MockDataSource
from src.mcp_server.server import STREAMABLE_HTTP_PATH, build_server, build_streamable_http_app
from src.runtime.mcp_backend import MCPBackend
from src.runtime.tool_invoker import InProcessToolBackend
from src.tools.schemas import ToolResult

FAMILY_CALLS = {
    "fitment": ("fitment_lookup", {"make": "Toyota", "model": "FJ40", "year": 1978, "part_type": "body_panels"}),
    "manual": ("manual_search", {"query": "重型悬挂套件安装", "top_k": 2}),
    "pricing": ("inventory_pricing", {"part_number": "BP-FJ40-78", "quantity": 12, "loyalty_tier": "vip"}),
    "customer": ("customer_history", {"customer_id": "B204"}),
}

LOCAL = InProcessToolBackend(MockDataSource())


def local_dict(name: str, args: dict) -> dict:
    return LOCAL.call(name, args, 10.0).model_dump(mode="json")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def stdio_backend():
    backend = MCPBackend(None, forwarded_env={"DATA_SOURCE": "mock"})
    yield backend
    backend.close()


@pytest.mark.parametrize("family", sorted(FAMILY_CALLS))
def test_family_call_returns_the_same_result_as_the_local_backend(stdio_backend, family):
    name, args = FAMILY_CALLS[family]

    result = stdio_backend.call(name, args, 10.0)

    assert isinstance(result, ToolResult)
    assert result.ok is True
    assert result.model_dump(mode="json") == local_dict(name, args)


@pytest.mark.parametrize(
    ("name", "args", "error_type"),
    [
        ("fitment_lookup", {"make": "Toyota"}, "ValidationError"),
        ("inventory_pricing", {"part_number": "BP-FJ40-78", "quantity": 0}, "ValidationError"),
        ("unknown_tool", {}, "ToolNotFound"),
    ],
)
def test_invalid_call_returns_the_local_error_result(stdio_backend, name, args, error_type):
    expected = local_dict(name, args)
    assert expected["ok"] is False and expected["error_type"] == error_type

    result = stdio_backend.call(name, args, 10.0)

    assert result.model_dump(mode="json") == expected


def test_timeout_returns_error_result_and_the_session_keeps_working(stdio_backend):
    name, args = FAMILY_CALLS["pricing"]
    assert stdio_backend.call(name, args, 10.0).ok is True  # the session is open before the timed call

    # A zero timeout expires before the call starts, so the result does not depend on machine speed.
    timed_out = stdio_backend.call(name, args, 0.0)

    assert timed_out.ok is False
    assert timed_out.error_type == "ToolTimeout"
    assert stdio_backend.call(name, args, 10.0).model_dump(mode="json") == local_dict(name, args)


def test_killed_server_returns_error_result_then_reconnects():
    name, args = FAMILY_CALLS["customer"]
    before = child_pids()
    backend = MCPBackend(None, forwarded_env={"DATA_SOURCE": "mock"})
    try:
        assert backend.call(name, args, 10.0).ok is True
        children = child_pids() - before
        assert len(children) == 1
        for pid in children:
            os.kill(pid, signal.SIGKILL)
            assert wait_until_dead(pid)

        broken = backend.call(name, args, 10.0)
        recovered = backend.call(name, args, 10.0)

        assert broken.ok is False
        assert broken.error_type == "McpTransportError"
        assert recovered.model_dump(mode="json") == local_dict(name, args)
    finally:
        backend.close()


def test_refused_url_returns_error_result_and_does_not_raise():
    backend = MCPBackend(f"http://127.0.0.1:{free_port()}/mcp")
    try:
        result = backend.call(*FAMILY_CALLS["customer"], 15.0)
    finally:
        backend.close()

    assert result.ok is False
    assert result.error_type == "McpTransportError"


def test_malformed_url_returns_error_result_and_does_not_raise():
    backend = MCPBackend("not a url")
    try:
        result = backend.call(*FAMILY_CALLS["customer"], 5.0)
    finally:
        backend.close()

    assert result.ok is False
    assert result.error_type in {"McpTransportError", "ToolTimeout"}


def test_streamable_http_returns_the_same_result_as_the_local_backend():
    app = build_streamable_http_app(build_server(create_data_source("mock")))
    name, args = FAMILY_CALLS["manual"]

    with run_app_in_thread(app) as base_url:
        backend = MCPBackend(base_url + STREAMABLE_HTTP_PATH)
        try:
            result = backend.call(name, args, 10.0)
        finally:
            backend.close()

    assert result.model_dump(mode="json") == local_dict(name, args)


def test_one_session_serves_many_calls_and_close_ends_the_child_process():
    name, args = FAMILY_CALLS["fitment"]
    before = child_pids()

    with MCPBackend(None, forwarded_env={"DATA_SOURCE": "mock"}) as backend:
        for _ in range(3):
            assert backend.call(name, args, 10.0).ok is True
        started = child_pids() - before
        assert len(started) == 1, "three calls should share one server process"

    assert backend.call(name, args, 10.0).error_type == "BackendClosed"
    assert wait_until_gone(started) == set()
    backend.close()  # closing twice is safe


def test_closing_a_backend_that_was_never_used_starts_no_process():
    before = child_pids()
    backend = MCPBackend(None, forwarded_env={"DATA_SOURCE": "mock"})

    backend.close()

    assert child_pids() == before
