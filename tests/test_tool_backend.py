"""TOOL_BACKEND selection, the startup error for unknown values, and the shared backend (task 7.2).

Validates: Requirements 4.4, 5.2

Each test clears the four backend settings with empty values. An empty value counts as unset, and
load_dotenv does not replace a variable that is already set, so a developer's .env cannot change
the result of these tests.
"""

import pytest

from process_support import child_pids, wait_until_gone
from src.agent.graph import create_agent_graph, process_inquiry
from src.runtime.mcp_backend import MCPBackend
from src.runtime.tool_backend import (
    ToolBackendConfigError,
    close_shared_tool_backend,
    create_tool_backend_from_env,
    shared_tool_backend,
    tool_backend_mode,
)
from src.runtime.tool_invoker import InProcessToolBackend
from src.tools.schemas import ToolResult

SETTINGS = ("TOOL_BACKEND", "MCP_SERVER_URL", "DATA_SOURCE", "BUSINESS_API_URL")


@pytest.fixture(autouse=True)
def clean_backend_settings(monkeypatch):
    for name in SETTINGS:
        monkeypatch.setenv(name, "")
    yield
    close_shared_tool_backend()


@pytest.mark.parametrize("raw", [None, "", "   ", "local", "LOCAL", " Local "])
def test_unset_empty_or_local_selects_the_local_backend(monkeypatch, raw):
    monkeypatch.setenv("DATA_SOURCE", "mock")
    if raw is not None:
        monkeypatch.setenv("TOOL_BACKEND", raw)

    backend = create_tool_backend_from_env()

    assert isinstance(backend, InProcessToolBackend)
    backend.close()


def test_mcp_selects_the_mcp_backend_over_stdio_when_no_url_is_set(monkeypatch):
    monkeypatch.setenv("TOOL_BACKEND", "mcp")

    backend = create_tool_backend_from_env()

    assert isinstance(backend, MCPBackend)
    assert backend.transport == "stdio"
    backend.close()


def test_mcp_selects_streamable_http_when_mcp_server_url_is_set(monkeypatch):
    monkeypatch.setenv("TOOL_BACKEND", "mcp")
    monkeypatch.setenv("MCP_SERVER_URL", "http://127.0.0.1:9/mcp")

    backend = create_tool_backend_from_env()

    assert isinstance(backend, MCPBackend)
    assert backend.transport == "streamable-http"
    backend.close()


@pytest.mark.parametrize("raw", ["remote", "mcp2", "local,mcp", "http"])
def test_unknown_tool_backend_fails_at_startup_without_falling_back(monkeypatch, raw):
    monkeypatch.setenv("TOOL_BACKEND", raw)

    with pytest.raises(ToolBackendConfigError, match="TOOL_BACKEND must be one of local, mcp"):
        create_tool_backend_from_env()
    # The workflow checks the same setting when its graph is built, before any run starts.
    with pytest.raises(ToolBackendConfigError, match="TOOL_BACKEND"):
        create_agent_graph()
    with pytest.raises(ToolBackendConfigError, match="TOOL_BACKEND"):
        process_inquiry("B204 上次的同样的零件")


def test_tool_backend_mode_normalizes_case_and_whitespace():
    assert tool_backend_mode(None) == "local"
    assert tool_backend_mode("  MCP ") == "mcp"
    with pytest.raises(ToolBackendConfigError, match="got 'remote'"):
        tool_backend_mode("remote")


def test_shared_backend_is_reused_until_the_configuration_changes(monkeypatch):
    monkeypatch.setenv("TOOL_BACKEND", "local")
    monkeypatch.setenv("DATA_SOURCE", "mock")
    first = shared_tool_backend()

    assert shared_tool_backend() is first

    monkeypatch.setenv("TOOL_BACKEND", "mcp")
    second = shared_tool_backend()

    assert isinstance(second, MCPBackend)
    assert second is not first


def test_shared_mcp_backend_keeps_one_server_process_for_all_runs(monkeypatch):
    monkeypatch.setenv("TOOL_BACKEND", "mcp")
    monkeypatch.setenv("DATA_SOURCE", "mock")
    before = child_pids()

    backend = shared_tool_backend()
    results = [backend.call("customer_history", {"customer_id": "B204"}, 10.0) for _ in range(2)]

    started = child_pids() - before
    assert all(isinstance(result, ToolResult) and result.ok for result in results)
    assert len(started) == 1
    close_shared_tool_backend()
    assert wait_until_gone(started) == set()
