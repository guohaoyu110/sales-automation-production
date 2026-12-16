"""The workflow and Agent_Subgraph run on the backend chosen by TOOL_BACKEND (task 7.2).

Validates: Requirements 2.1, 4.4, 5.2, 6.2

The model is scripted and is injected through DeepSeekChatModel.from_config, so the default
runtime path (default_agent_runtime -> shared_tool_backend -> Agent_Subgraph) runs unchanged.
No request reaches DeepSeek.
"""

import socket

import pytest

from runtime_support import ScriptedModel, reply, tool_outputs
from src.agent.graph import process_inquiry
from src.runtime.assistants import DeepSeekChatModel
from src.runtime.mcp_backend import MCPBackend
from src.runtime.model import ModelServerError
from src.runtime.policy import AgentPolicy
from src.runtime.tool_backend import close_shared_tool_backend, shared_tool_backend
from src.runtime.tool_invoker import InProcessToolBackend

pytestmark = pytest.mark.usefixtures("no_llm_network")

ANALYSIS_B204 = "请分析客户 B204 的采购情况"


def _history(messages, tools, timeout):
    return reply(tool_calls=[("customer_history", {"customer_id": "B204"})])


def _analysis(messages, tools, timeout):
    return reply(tool_calls=[("sales_analysis", {"customer_id": "B204"})])


def _report(messages, tools, timeout):
    customer = tool_outputs(messages, "customer_history")[-1]
    analysis = tool_outputs(messages, "sales_analysis")[-1]
    return reply(tool_calls=[("report_generation", {
        "report_type": "customer_analysis",
        "customer_id": "B204",
        "customer_name": customer["name"],
        "loyalty_tier": customer["loyalty_tier"],
        "analysis": analysis,
    })])


def _closing(messages, tools, timeout):
    return reply("完成")


def analysis_script():
    return [_history, _analysis, _report, _closing]


@pytest.fixture(autouse=True)
def mock_data_and_no_retry_wait(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE", "mock")
    monkeypatch.setenv("MCP_SERVER_URL", "")
    # Retry backoff is not what these tests check. Zero backoff keeps the runs fast.
    monkeypatch.setattr(AgentPolicy, "from_env", classmethod(lambda cls: AgentPolicy(backoff_base_s=0.0)))
    yield
    close_shared_tool_backend()


def run_workflow(monkeypatch, mode: str, script: list) -> tuple[dict, ScriptedModel]:
    monkeypatch.setenv("TOOL_BACKEND", mode)
    model = ScriptedModel(script)
    monkeypatch.setattr(DeepSeekChatModel, "from_config", staticmethod(lambda: model))
    return process_inquiry(ANALYSIS_B204), model


def summary(state: dict) -> dict:
    output = state["agent_output"]
    return {
        "status": state["status"],
        "route": state["route_decision"],
        "tools": [entry["tool_name"] for entry in output["tool_log"]],
        "tool_ok": [entry["ok"] for entry in output["tool_log"]],
        "tool_calls_used": output["tool_calls_used"],
        "final_output": state["final_output"],
    }


def test_analysis_run_on_mcp_has_the_same_status_as_on_local(monkeypatch):
    local_state, _ = run_workflow(monkeypatch, "local", analysis_script())
    assert isinstance(shared_tool_backend(), InProcessToolBackend)

    mcp_state, model = run_workflow(monkeypatch, "mcp", analysis_script())
    assert isinstance(shared_tool_backend(), MCPBackend)

    assert summary(mcp_state) == summary(local_state)
    assert summary(mcp_state)["status"] == "completed"
    assert summary(mcp_state)["tools"] == ["customer_history", "sales_analysis", "report_generation"]
    assert all(summary(mcp_state)["tool_ok"])
    assert "累计金额：$3,393.47" in mcp_state["final_output"]
    assert len(model.calls) == 4


def test_dead_mcp_server_fails_the_tool_calls_and_the_run_still_ends(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
    monkeypatch.setenv("MCP_SERVER_URL", f"http://127.0.0.1:{dead_port}/mcp")
    script = [_history, _analysis] + [ModelServerError("503")] * 3

    state, _ = run_workflow(monkeypatch, "mcp", script)

    output = state["agent_output"]
    agent_calls = [entry for entry in output["tool_log"] if entry["phase"] == "agent"]
    degrade_calls = [entry for entry in output["tool_log"] if entry["phase"] == "degrade"]
    assert [entry["ok"] for entry in agent_calls] == [False, False]
    assert {entry["error_type"] for entry in agent_calls} == {"McpTransportError"}
    # The degrade step's customer_history call goes through the same dead server and fails too,
    # so there is no customer data for a report. The run goes to takeover.
    assert [(entry["tool_name"], entry["ok"]) for entry in degrade_calls] == [("customer_history", False)]
    assert state["status"] == "waiting_takeover"
    assert state["final_output"] == ""
    assert state["status"] != "failed"
