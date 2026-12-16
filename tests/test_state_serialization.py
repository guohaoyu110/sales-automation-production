"""
AgentState 扩展字段与序列化往返测试（任务 3.4，P8）。

Validates: Requirements 7.1
"""

import json

import pytest
from pydantic import BaseModel

from src.agent import graph as graph_module
from src.agent.graph import process_inquiry
from src.agent.state import (
    AgentState,
    VehicleParams,
    create_initial_state,
    deserialize_state,
    serialize_state,
)
from src.tools.schemas import ToolResult

pytestmark = pytest.mark.usefixtures("no_llm_network")


class _CustomerSummary(BaseModel):
    customer_id: str
    order_count: int

# 每条路由路径至少一个输入：Router 分支、原有节点路径的各个终态
ROUTE_PATH_INQUIRIES = {
    "router_followup": "福特Mustang的排气系统",
    "analysis_entry": "请分析客户 B204 的采购情况",
    "normal_quote": "B204 上次的同样的零件",
    "human_approval": "B204 上次的同样的零件，额外30%折扣",
    "tech_review": "丰田FJ40的车身面板，1978年的，要2套",
    "completeness_followup": "福特Mustang的排气系统，2.3T EcoBoost发动机",
}


def _round_trip(state: AgentState) -> AgentState:
    """经过真正的 JSON 文本往返，而不只是 Python 对象往返。"""
    return deserialize_state(json.loads(json.dumps(serialize_state(state), ensure_ascii=False)))


def _assert_round_trip(state: AgentState):
    restored = _round_trip(state)

    assert restored == state
    assert set(restored) == set(AgentState.__annotations__)
    assert isinstance(restored["extracted_params"], VehicleParams)


@pytest.mark.parametrize("path_name", list(ROUTE_PATH_INQUIRIES))
def test_round_trip_for_each_route_path(path_name):
    """P8: deserialize(serialize(s)) equals s for states produced by every route path."""
    state = process_inquiry(ROUTE_PATH_INQUIRIES[path_name])

    _assert_round_trip(state)


def test_round_trip_for_takeover_path(monkeypatch):
    def fail(missing_fields, params):
        raise RuntimeError("template unavailable")

    monkeypatch.setattr(graph_module.professional_output, "generate_follow_up", fail)
    state = process_inquiry("福特Mustang的排气系统")

    assert state["status"] == "waiting_takeover"
    _assert_round_trip(state)


def test_round_trip_for_initial_state():
    _assert_round_trip(create_initial_state("测试询盘"))


def test_round_trip_keeps_tool_results_and_agent_output():
    """The agent branch fills tool_results and agent_output (task 4); the fields must survive the round trip."""
    state = create_initial_state("请分析客户 B204 的采购情况")
    state["task_type"] = "analysis_report"
    state["mode"] = "agent"
    state["routing_reasons"] = ["客户分析与报告：询盘包含分析或报告意图"]
    state["tool_results"] = [
        ToolResult.success("customer_history", _CustomerSummary(customer_id="B204", order_count=2)),
        ToolResult.failure("sales_analysis", "ValidationError", "customer_id is required"),
    ]
    state["agent_output"] = {"summary": "两笔订单", "order_count": 2}
    state["status"] = "degraded"
    state["failure"] = "模型超时"

    _assert_round_trip(state)
    restored = _round_trip(state)
    assert all(isinstance(result, ToolResult) for result in restored["tool_results"])
    assert restored["tool_results"][0].output == {"customer_id": "B204", "order_count": 2}
    assert restored["tool_results"][1].error_type == "ValidationError"


def test_serialized_form_is_plain_json_types():
    state = process_inquiry("B204 上次的同样的零件")

    data = serialize_state(state)

    assert isinstance(data["extracted_params"], dict)
    assert json.loads(json.dumps(data)) == data


def test_initial_state_has_phase_two_fields():
    state = create_initial_state("测试询盘")

    assert state["task_type"] is None
    assert state["mode"] is None
    assert state["routing_reasons"] == []
    assert state["tool_results"] == []
    assert state["agent_output"] is None
    assert state["status"] == "running"
    assert state["failure"] is None
