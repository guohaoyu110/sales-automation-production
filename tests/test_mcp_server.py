"""MCP server for the business tools (requirement 5.1, task 7.1).

Most tests run the server in process over the SDK's memory transport. The streamable-HTTP test
serves the app on a background thread (live_server). One stdio test starts the CLI as a child
process. The stdio client ends that process when its block exits.
"""

import json
import sys
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.memory import create_connected_server_and_client_session

from live_server import run_app_in_thread
from src.datasource.factory import create_data_source
from src.mcp_server.__main__ import main, parse_args
from src.mcp_server.server import (
    STREAMABLE_HTTP_PATH,
    TOOL_TIMEOUT_S,
    build_server,
    build_streamable_http_app,
)
from src.runtime.tool_invoker import InProcessToolBackend
from src.runtime.tool_specs import openai_tool
from src.tools.schemas import (
    CustomerHistoryInput,
    FitmentLookupInput,
    InstallRulesInput,
    InventoryPricingInput,
    ManualSearchInput,
    ModificationLookupInput,
    ReportRequestAdapter,
    SalesAnalysisInput,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_TOOLS = sorted(
    [
        "fitment_lookup",
        "install_rules_lookup",
        "modification_lookup",
        "manual_search",
        "inventory_pricing",
        "customer_history",
        "sales_analysis",
        "report_generation",
    ]
)

# Each tool's schema must equal the one generated from its Pydantic input model. report_generation
# takes a union model (ReportRequestAdapter), so its adapter supplies the schema.
PYDANTIC_SCHEMAS = {
    "fitment_lookup": FitmentLookupInput.model_json_schema,
    "install_rules_lookup": InstallRulesInput.model_json_schema,
    "modification_lookup": ModificationLookupInput.model_json_schema,
    "manual_search": ManualSearchInput.model_json_schema,
    "inventory_pricing": InventoryPricingInput.model_json_schema,
    "customer_history": CustomerHistoryInput.model_json_schema,
    "sales_analysis": SalesAnalysisInput.model_json_schema,
    "report_generation": ReportRequestAdapter.json_schema,
}

# One tool per family, with arguments that return data from the mock source.
FAMILY_CALLS = {
    "fitment": ("fitment_lookup", {"make": "Toyota", "model": "FJ40", "year": 1978, "part_type": "body_panels"}),
    "manual": ("manual_search", {"query": "重型悬挂套件安装", "top_k": 2}),
    "pricing": ("inventory_pricing", {"part_number": "BP-FJ40-78", "quantity": 12, "loyalty_tier": "vip"}),
    "customer": ("customer_history", {"customer_id": "B204"}),
}


@pytest.fixture
def source():
    return create_data_source("mock")


def local_result(source, name, args) -> dict:
    """The ToolResult the local tool path returns for this call, as JSON-compatible data."""
    return InProcessToolBackend(source).call(name, args, TOOL_TIMEOUT_S).model_dump(mode="json")


def tool_payload(result) -> dict:
    assert [content.type for content in result.content] == ["text"]
    return json.loads(result.content[0].text)


def run_in_memory_session(source, action):
    """Run `action(session)` against the server over the in-memory transport. The session is initialized."""

    async def run():
        async with create_connected_server_and_client_session(build_server(source)) as session:
            return await action(session)

    return anyio.run(run)


def listed_tools(source):
    async def action(session):
        return (await session.list_tools()).tools

    return run_in_memory_session(source, action)


def tools_by_name(source) -> dict:
    return {tool.name: tool for tool in listed_tools(source)}


def test_lists_exactly_the_eight_business_tools(source):
    assert sorted(tool.name for tool in listed_tools(source)) == EXPECTED_TOOLS


@pytest.mark.parametrize("name", EXPECTED_TOOLS)
def test_listed_tool_matches_pydantic_model_and_local_definition(source, name):
    tool = tools_by_name(source)[name]

    expected_schema = PYDANTIC_SCHEMAS[name]()
    expected_schema.pop("title", None)
    # MCP requires an object at the root. report_generation's union schema has no root "type".
    expected_schema.setdefault("type", "object")
    assert tool.inputSchema == expected_schema

    local = openai_tool(name)["function"]
    assert tool.description == local["description"]
    assert tool.description.strip()
    assert tool.inputSchema == {"type": "object", **local["parameters"]}


@pytest.mark.parametrize("family", sorted(FAMILY_CALLS))
def test_family_result_matches_local_tool(source, family):
    name, args = FAMILY_CALLS[family]
    expected = local_result(source, name, args)
    assert expected["ok"] is True

    async def action(session):
        return await session.call_tool(name, args)

    result = run_in_memory_session(source, action)

    assert result.isError is False
    assert tool_payload(result) == expected


@pytest.mark.parametrize(
    ("name", "args", "error_type"),
    [
        ("fitment_lookup", {"make": "Toyota"}, "ValidationError"),
        (
            "fitment_lookup",
            {"make": "Toyota", "model": "FJ40", "year": 1978, "part_type": "body_panels", "color": "red"},
            "ValidationError",
        ),
        ("unknown_tool", {}, "ToolNotFound"),
    ],
)
def test_invalid_call_returns_error_result_not_exception(source, name, args, error_type):
    expected = local_result(source, name, args)
    assert expected["ok"] is False
    assert expected["error_type"] == error_type

    async def action(session):
        return await session.call_tool(name, args)

    result = run_in_memory_session(source, action)

    assert result.isError is True
    assert tool_payload(result) == expected


def test_streamable_http_serves_the_same_tools(source):
    name, args = FAMILY_CALLS["manual"]
    expected = local_result(source, name, args)
    app = build_streamable_http_app(build_server(source))

    with run_app_in_thread(app) as base_url:

        async def action():
            async with streamable_http_client(base_url + STREAMABLE_HTTP_PATH) as (read, write, _session_id):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    result = await session.call_tool(name, args)
                    return listed, result

        listed, result = anyio.run(action)

    assert sorted(tool.name for tool in listed.tools) == EXPECTED_TOOLS
    assert result.isError is False
    assert tool_payload(result) == expected


def test_stdio_cli_lists_and_calls_tools():
    name, args = FAMILY_CALLS["pricing"]
    expected = local_result(create_data_source("mock"), name, args)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "src.mcp_server"],  # stdio is the default transport
        env={"DATA_SOURCE": "mock"},
        cwd=REPO_ROOT,
    )

    async def action():
        with anyio.fail_after(60):
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    result = await session.call_tool(name, args)
                    return listed, result

    listed, result = anyio.run(action)

    assert sorted(tool.name for tool in listed.tools) == EXPECTED_TOOLS
    assert result.isError is False
    assert tool_payload(result) == expected


def test_stdio_is_the_default_transport():
    assert parse_args([]).transport == "stdio"


def test_cli_refuses_prod_without_business_api_url(monkeypatch, capsys):
    # An empty value counts as unset, and load_dotenv does not override variables that are set.
    monkeypatch.setenv("DATA_SOURCE", "prod")
    monkeypatch.setenv("BUSINESS_API_URL", "")

    assert main(["--transport", "stdio"]) == 2
    assert "BUSINESS_API_URL" in capsys.readouterr().err
