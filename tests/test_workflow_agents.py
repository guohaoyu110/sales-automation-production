"""Agent nodes inside the workflow: technician assistant (task 4.5) and customer-analysis entry (task 4.6).

Validates: Requirements 1.3, 1.4, 2.2, 3.5, 6.2, 6.3, 6.5 and Property 5 at the workflow level.

The model is scripted. The tools are the production in-process invoker over MockDataSource.
Phase-1 LLM extraction is disabled, so the rule-based fallback runs and the tests need no network.
"""

import json

import pytest

from src.agent.graph import process_inquiry
from src.agent.human_review import suggest_tech_defaults
from src.agent.state import RouteDecision
from src.datasource.mock import MockDataSource
from src.runtime.assistants import AgentRuntime, technician_form_prefill
from src.runtime.model import ModelServerError
from src.runtime.policy import AgentPolicy
from src.runtime.tool_invoker import InProcessToolBackend, as_invoker
from runtime_support import FakeClock, ScriptedModel, reply, tool_outputs

pytestmark = pytest.mark.usefixtures("no_llm_network")

TECH_INQUIRY = "丰田FJ40的车身面板，改装 LS3 发动机"
ANALYSIS_B204 = "请分析客户 B204 的采购情况"
ANALYSIS_CUST_001 = "给 cust_001 出一份采购报告"

# Fields that describe the business result of a case. The assistant must not change them.
BUSINESS_KEYS = [
    "task_type", "mode", "route_decision", "status", "confidence_score", "customer_history",
    "line_items", "inventory_status", "price_calculation", "review_record", "missing_fields",
    "extracted_params", "installation_prerequisites",
]


def make_runtime(script):
    clock = FakeClock()
    model = ScriptedModel(script)
    invoker = as_invoker(InProcessToolBackend(MockDataSource()), 10.0)
    runtime = AgentRuntime(model=model, invoke_tool=invoker, policy=AgentPolicy(), clock=clock, sleep=clock.sleep)
    return runtime, model


def tool_names(state):
    return [entry["tool_name"] for entry in state["agent_output"]["tool_log"]]


# ---- technician assistant (4.5) -------------------------------------------------

def _fitment_step(messages, tools, timeout):
    return reply(tool_calls=[("fitment_lookup", {
        "make": "toyota", "model": "fj40", "year": 1978, "part_type": "body_panels"})])


def _manual_step(messages, tools, timeout):
    return reply(tool_calls=[("manual_search", {"query": "车身面板 定位 固定"})])


def _prefill_step(messages, tools, timeout):
    fitment = tool_outputs(messages, "fitment_lookup")[-1]
    hits = tool_outputs(messages, "manual_search")[-1]["hits"]
    body = {
        "main_part": fitment["part_number"],
        "accessories": [],
        "findings": [f"适配置信度 {fitment['confidence']}"],
        "manual_refs": [f"{hits[0]['document']} / {hits[0]['section']}"],
        "notes": "",
    }
    return reply(json.dumps(body, ensure_ascii=False))


def test_standard_quote_never_calls_the_agent_model():
    # Without the LLM, "1978年的" is not parsed, so the FJ40 body-panel inquiry is not a standard quote here.
    # A repurchase by customer ID has full confidence and stays on the workflow path.
    runtime, model = make_runtime([])

    state = process_inquiry("B204 上次的同样的零件", agent_runtime=runtime)

    assert state["route_decision"] == RouteDecision.NORMAL_QUOTE
    assert model.calls == []


def test_technician_review_runs_the_assistant_once_and_prefills_the_form():
    runtime, model = make_runtime([_fitment_step, _manual_step, _prefill_step])

    state = process_inquiry(TECH_INQUIRY, agent_runtime=runtime)

    assert state["route_decision"] == RouteDecision.TECH_REVIEW
    assert state["status"] == "waiting_review"
    assert state["agent_output"]["status"] == "completed"
    assert tool_names(state) == ["fitment_lookup", "manual_search"]
    assert len(model.calls) == 3
    assert technician_form_prefill(state)[0] == "BP-FJ40-78"


def test_assistant_output_does_not_change_route_price_discount_or_inventory():
    completed, _ = make_runtime([_fitment_step, _manual_step, _prefill_step])
    degraded, _ = make_runtime([ModelServerError("503")] * 3)

    with_prefill = process_inquiry(TECH_INQUIRY, agent_runtime=completed)
    with_degrade = process_inquiry(TECH_INQUIRY, agent_runtime=degraded)

    assert with_prefill["agent_output"]["status"] == "completed"
    assert with_degrade["agent_output"]["status"] == "degraded"
    for key in BUSINESS_KEYS:
        assert with_prefill[key] == with_degrade[key], key


def test_degraded_assistant_falls_back_to_the_phase1_form_defaults():
    runtime, _ = make_runtime([ModelServerError("503")] * 3)

    state = process_inquiry(TECH_INQUIRY, agent_runtime=runtime)

    assert state["agent_output"]["status"] == "degraded"
    assert technician_form_prefill(state) == suggest_tech_defaults(state)


# ---- customer-analysis entry (4.6) ----------------------------------------------

def _history_step(customer_id):
    return lambda messages, tools, timeout: reply(tool_calls=[("customer_history", {"customer_id": customer_id})])


def _analysis_step(customer_id):
    return lambda messages, tools, timeout: reply(tool_calls=[("sales_analysis", {"customer_id": customer_id})])


def _report_step(customer_id):
    def step(messages, tools, timeout):
        customer = tool_outputs(messages, "customer_history")[-1]
        analysis = tool_outputs(messages, "sales_analysis")[-1]
        return reply(tool_calls=[("report_generation", {
            "report_type": "customer_analysis",
            "customer_id": customer_id,
            "customer_name": customer["name"],
            "loyalty_tier": customer["loyalty_tier"],
            "analysis": analysis,
        })])
    return step


def _closing_step(messages, tools, timeout):
    return reply("完成")


def analysis_script(customer_id):
    return [_history_step(customer_id), _analysis_step(customer_id), _report_step(customer_id), _closing_step]


def test_analysis_report_comes_from_report_generation():
    runtime, _ = make_runtime(analysis_script("B204"))

    state = process_inquiry(ANALYSIS_B204, agent_runtime=runtime)

    assert state["task_type"] == "analysis_report"
    assert state["route_decision"] == RouteDecision.ANALYSIS_REPORT
    assert state["status"] == "completed"
    assert state["failure"] is None
    assert state["customer_id"] == "B204"
    assert state["agent_output"]["kind"] == "customer_report"
    assert state["final_output"].startswith("# 客户分析报告")
    assert "累计金额：$3,393.47" in state["final_output"]
    assert tool_names(state) == ["customer_history", "sales_analysis", "report_generation"]
    assert state["price_calculation"] == {}
    assert state["execution_trace"][2] == "客户分析进入 agent 分支（客户编号 B204）"


def test_cust_001_is_detected_and_analysed():
    runtime, _ = make_runtime(analysis_script("cust_001"))

    state = process_inquiry(ANALYSIS_CUST_001, agent_runtime=runtime)

    assert state["customer_id"] == "cust_001"
    assert state["status"] == "completed"
    assert "John Smith（cust_001）" in state["final_output"]


def test_missing_customer_id_asks_for_it_and_does_not_call_the_model():
    runtime, model = make_runtime([])

    state = process_inquiry("请帮我分析一下最近的采购情况", agent_runtime=runtime)

    assert state["route_decision"] == RouteDecision.ASK_FOLLOWUP
    assert state["status"] == "completed"
    assert "客户编号" in state["final_output"]
    assert model.calls == []


def test_degraded_analysis_keeps_only_the_metrics():
    runtime, _ = make_runtime(analysis_script("B204")[:2] + [ModelServerError("503")] * 3)

    state = process_inquiry(ANALYSIS_B204, agent_runtime=runtime)

    assert state["status"] == "degraded"
    assert state["agent_output"]["kind"] == "customer_report_degraded"
    assert "降级说明" in state["final_output"]
    assert "累计金额：$3,393.47" in state["final_output"]
    assert state["failure"]


def test_analysis_without_sales_data_goes_to_takeover_with_no_report():
    runtime, _ = make_runtime([_history_step("X999")] + [ModelServerError("503")] * 3)

    state = process_inquiry("请分析客户 X999 的采购情况", agent_runtime=runtime)

    assert state["status"] == "waiting_takeover"
    assert state["final_output"] == ""
    assert state["agent_output"]["takeover"]["state_before"] == "degrade_failed"
    assert any(line.startswith("转人工接管") for line in state["execution_trace"])
