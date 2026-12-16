"""Technician assistant (task 4.5) and its business-result invariance (task 4.8, Property 5).

Validates: Requirements 1.3, 3.5, 6.5
Property 5: for a case routed to technician review, the route, price, discount and inventory are
the same before and after the agent runs.

The workflow state comes from process_inquiry with the rule-based fallback (LLM disabled), so
the case is real. The model is scripted and the tools are real.
"""

import copy
import json

import pytest

from src.agent.graph import process_inquiry
from src.agent.human_review import suggest_tech_defaults
from src.agent.state import RouteDecision
from src.runtime.assistants import run_technician_assist, technician_form_prefill
from src.runtime.model import ModelServerError
from runtime_support import FakeClock, ScriptedModel, ToolRecorder, reply, tool_outputs

pytestmark = pytest.mark.usefixtures("no_llm_network")

TECH_INQUIRY = "丰田FJ40的车身面板，改装 LS3 发动机"
REPEAT_ORDER_INQUIRY = "B204 上次的同样的零件"

# Fields the assistant may change. Everything else must be identical after the run.
ASSISTANT_OWNED = {"tool_results", "agent_output", "execution_trace"}


def tech_state():
    state = process_inquiry(TECH_INQUIRY)
    assert state["route_decision"] == RouteDecision.TECH_REVIEW
    return state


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


def run_assist(state, script):
    clock = FakeClock()
    model = ScriptedModel(script)
    invoker = ToolRecorder()
    new_state = run_technician_assist(
        state, model=model, invoke_tool=invoker, clock=clock, sleep=clock.sleep,
    )
    return new_state, model, invoker


def assert_business_fields_unchanged(before, after):
    for key in before:
        if key in ASSISTANT_OWNED or key in ("status", "failure"):
            continue
        assert after[key] == before[key], f"assistant changed {key}"


def test_assistant_prefills_the_form_and_keeps_the_review_state():
    state = tech_state()
    before = copy.deepcopy(state)

    new_state, model, invoker = run_assist(state, [_fitment_step, _manual_step, _prefill_step])

    assert new_state["agent_output"]["status"] == "completed"
    assert new_state["agent_output"]["result"]["kind"] == "technician_prefill"
    assert invoker.calls == ["fitment_lookup", "manual_search"]
    assert new_state["status"] == "waiting_review"
    assert new_state["route_decision"] == RouteDecision.TECH_REVIEW
    assert_business_fields_unchanged(before, new_state)
    assert new_state["execution_trace"][-1].startswith("技师复核助手（agent）：已预填")
    # Transitions are written into the workflow trace, one line each, in order. The workflow already ran
    # the assistant once when it built tech_state(), so only the lines this run added are checked.
    added_lines = new_state["execution_trace"][len(state["execution_trace"]):]
    transition_lines = [line for line in added_lines if line.startswith("Agent 迁移")]
    assert transition_lines == [
        "Agent 迁移: 开始 → agent_model（run_started）",
        "Agent 迁移: agent_model → tool_exec（tool_calls_present）",
        "Agent 迁移: tool_exec → agent_model（tool_results_appended）",
        "Agent 迁移: agent_model → tool_exec（tool_calls_present）",
        "Agent 迁移: tool_exec → agent_model（tool_results_appended）",
        "Agent 迁移: agent_model → finalize（final_output_valid）",
    ]
    assert state == before  # the input state object is not modified


def test_form_prefill_uses_the_validated_output():
    new_state, _, _ = run_assist(tech_state(), [_fitment_step, _manual_step, _prefill_step])

    main_part, accessories, notes = technician_form_prefill(new_state)

    assert main_part == "BP-FJ40-78"
    assert accessories == []
    assert "适配置信度" in notes
    assert "参考手册：FJ40 车身面板与悬挂安装手册 / 车身面板定位与固定" in notes


def test_model_is_offered_only_the_four_technician_tools():
    _, model, _ = run_assist(tech_state(), [reply(json.dumps({"main_part": None}))])

    assert set(model.calls[0]["tools"]) == {
        "fitment_lookup", "install_rules_lookup", "modification_lookup", "manual_search",
    }


def test_price_field_in_the_output_is_rejected_and_business_fields_stay_put():
    state = tech_state()
    before = copy.deepcopy(state)
    priced = json.dumps({"main_part": None, "final_price": 1.0, "discount_rate": 0.5}, ensure_ascii=False)

    new_state, _, _ = run_assist(state, [reply(priced)])

    assert new_state["agent_output"]["status"] == "degraded"
    assert new_state["agent_output"]["result"]["kind"] == "technician_work_order"
    assert new_state["status"] == "waiting_review"
    assert_business_fields_unchanged(before, new_state)
    # Form falls back to the phase-1 defaults, which carry no pricing information
    assert technician_form_prefill(new_state) == suggest_tech_defaults(state)


def test_degraded_assistant_still_leaves_the_case_for_a_technician():
    state = tech_state()
    before = copy.deepcopy(state)
    failures = [ModelServerError("503")] * 3

    new_state, _, _ = run_assist(state, failures)

    assert new_state["agent_output"]["status"] == "degraded"
    assert "需人工复核" in new_state["agent_output"]["result"]["content"]
    assert new_state["status"] == "waiting_review"
    assert_business_fields_unchanged(before, new_state)


def test_invariance_holds_when_the_case_already_carries_prices_and_stock():
    """The business fields are not empty in this state. The assistant must still leave them alone."""
    state = tech_state()
    state["price_calculation"] = {
        "original_price": 1000.0, "final_price": 850.0, "system_price": 850.0,
        "total_discount_rate": 0.15, "margin_redline": 0.15, "loyalty_tier": "regular",
    }
    state["inventory_status"] = {"status": "low_stock", "status_display": "库存紧张", "can_fulfill": True}
    state["line_items"] = [{"part_number": "BP-FJ40-78", "quantity": 2, "unit_price": 425.0, "priced": True,
                            "final_total": 850.0, "original_total": 1000.0}]
    before = copy.deepcopy(state)

    new_state, _, _ = run_assist(state, [_fitment_step, _manual_step, _prefill_step])

    assert new_state["agent_output"]["status"] == "completed"
    assert new_state["price_calculation"] == before["price_calculation"]
    assert new_state["inventory_status"] == before["inventory_status"]
    assert new_state["line_items"] == before["line_items"]
    assert_business_fields_unchanged(before, new_state)


def test_assistant_refuses_a_case_that_is_not_waiting_for_a_technician():
    quote = process_inquiry(REPEAT_ORDER_INQUIRY)
    assert quote["route_decision"] == RouteDecision.NORMAL_QUOTE

    with pytest.raises(ValueError, match="tech_review"):
        run_technician_assist(quote, model=ScriptedModel([]), invoke_tool=ToolRecorder())
