"""Backend equivalence over a fixed set of inquiries (task 7.3, Property 9).

Validates: Requirements 5.2, 5.3

Each inquiry runs through process_inquiry twice: first with TOOL_BACKEND=local, then with
TOOL_BACKEND=mcp. The two runs must agree on the routing result (task type, mode, route, status),
the amounts (price_calculation, line items with unit prices and discounts, and the quote text),
and the agent runs (tool log in order, transitions and result). Equality is checked field by
field. The local run is also checked against the expected task type and route, so the set is
known to cover every task type.

Inquiry set. Six inquiries are based on phase-1 eval cases in eval/eval_report.json: three verbatim
(cases 3, 4, 12) and three rewritten in English (cases 7, 8, 11). One is a variant of case 8, one
is an English form of the non-standard pattern in cases 9 and 10, and one is new. Some English forms
are needed because the rule-based fallback runs when no model is available. Without a model, the
Chinese FJ40 wording reads 1978 as 2000 and sends the case to technician review. The Chinese Jeep
wording matches the non-standard keyword 改装. Each inquiry's source is recorded in INQUIRIES. The
analysis inquiry uses customer cust_001, not B204 (used by task 7.2).

Scope of the MCP backend. The agent subgraph and inventory_check call the tool backend. On the mcp
run, every inventory_pricing call for a quote goes to the MCP server, so the quoted amounts are
computed in the server process. customer_query and knowledge_query still import src/tools directly
and do not call the tool backend. This is a known gap (task 7.4). The per-inquiry count of MCP
inventory_pricing calls is checked in test_inventory_check_prices_each_line_item_through_the_mcp_server.
test_mcp_server_served_every_agent_tool_call confirms which agent calls the MCP server served.

Models: the agent paths use a scripted model, so no request reaches DeepSeek. The quote paths use no
model. Quote numbers and dates are masked before comparison, because they contain the time of the
run. Amounts are never masked.
"""

import copy
import json
import re
from dataclasses import dataclass

import pytest

from process_support import child_pids, wait_until_gone
from runtime_support import ScriptedModel, reply, tool_outputs
from src.agent.graph import process_inquiry
from src.agent.llm_service import LLMService
from src.agent.state import RouteDecision
from src.routing.router import TaskType
from src.runtime.mcp_backend import MCPBackend
from src.runtime.model import DeepSeekChatModel, ModelTransportError
from src.runtime.tool_backend import close_shared_tool_backend, shared_tool_backend


@dataclass(frozen=True)
class Inquiry:
    text: str
    task_type: TaskType
    mode: str
    route: RouteDecision
    status: str
    expects_discount: bool
    source: str


INQUIRIES: dict[str, Inquiry] = {
    "standard_quote": Inquiry(
        text="Need 2 sets of steel body panels for a 1978 Toyota FJ40.",
        task_type=TaskType.STANDARD_QUOTE, mode="workflow", route=RouteDecision.NORMAL_QUOTE,
        status="completed", expects_discount=False,
        source="eval case 3 (English, verbatim)",
    ),
    "standard_quote_bulk_discount": Inquiry(
        text="Need 12 sets of steel body panels for a 1978 Toyota FJ40.",
        task_type=TaskType.STANDARD_QUOTE, mode="workflow", route=RouteDecision.NORMAL_QUOTE,
        status="completed", expects_discount=True,
        source="English rewrite of eval case 7 (12 sets)",
    ),
    "standard_quote_repurchase": Inquiry(
        text="我是老客户B204，想按上次的订单再订一批，另外帮我查一下上一单的物流到哪了",
        task_type=TaskType.STANDARD_QUOTE, mode="workflow", route=RouteDecision.NORMAL_QUOTE,
        status="completed", expects_discount=True,
        source="eval case 12 (verbatim, repeat order with customer tier discount)",
    ),
    "followup_missing_engine": Inquiry(
        text="福特Mustang 2021年的排气系统，要1套",
        task_type=TaskType.FOLLOWUP, mode="workflow", route=RouteDecision.ASK_FOLLOWUP,
        status="completed", expects_discount=False,
        source="eval case 4 (verbatim)",
    ),
    "multi_part_order": Inquiry(
        text="Need brake and suspension parts for a 1995 Jeep Wrangler YJ, 1 set each.",
        task_type=TaskType.MULTI_PART, mode="workflow", route=RouteDecision.NORMAL_QUOTE,
        status="completed", expects_discount=False,
        source="English rewrite of eval case 11 (brake and suspension, one set each)",
    ),
    "discount_over_redline": Inquiry(
        text="Need 20 sets of steel body panels for a 1978 Toyota FJ40. "
             "Can you give an extra 8% discount on top of the bulk price?",
        task_type=TaskType.DISCOUNT_APPROVAL, mode="workflow", route=RouteDecision.HUMAN_APPROVAL,
        status="waiting_review", expects_discount=True,
        source="English rewrite of eval case 8 (20 sets, extra 8%)",
    ),
    "discount_within_redline": Inquiry(
        text="Need 2 sets of steel body panels for a 1978 Toyota FJ40, and please give an extra 8% off.",
        task_type=TaskType.DISCOUNT_APPROVAL, mode="workflow", route=RouteDecision.NORMAL_QUOTE,
        status="completed", expects_discount=True,
        source="variant of eval case 8 with 2 sets (extra 8% stays inside the 15% redline)",
    ),
    "nonstandard_technician": Inquiry(
        text="Toyota FJ40 body panels, I am doing an LS3 engine swap. Will the standard panels fit?",
        task_type=TaskType.NONSTANDARD_REVIEW, mode="agent", route=RouteDecision.TECH_REVIEW,
        status="waiting_review", expects_discount=False,
        source="English variant of the non-standard pattern in eval cases 9 and 10",
    ),
    "analysis_customer": Inquiry(
        text="请分析客户 cust_001 的采购情况，出一份报告",
        task_type=TaskType.ANALYSIS_REPORT, mode="agent", route=RouteDecision.ANALYSIS_REPORT,
        status="completed", expects_discount=False,
        source="not in the eval set; written for this test",
    ),
}

AGENT_KEYS = [key for key, spec in INQUIRIES.items() if spec.mode == "agent"]


def _technician_fitment(messages, tools, timeout):
    return reply(tool_calls=[("fitment_lookup", {
        "make": "toyota", "model": "fj40", "year": 1978, "part_type": "body_panels"})])


def _technician_rules(messages, tools, timeout):
    return reply(tool_calls=[("install_rules_lookup", {
        "make": "toyota", "model": "fj40", "part_type": "body_panels"})])


def _technician_manual(messages, tools, timeout):
    return reply(tool_calls=[("manual_search", {"query": "FJ40 车身面板 安装 固定"})])


def _technician_prefill(messages, tools, timeout):
    fitment = tool_outputs(messages, "fitment_lookup")[-1]
    hit = tool_outputs(messages, "manual_search")[-1]["hits"][0]
    body = {
        "main_part": fitment["part_number"],
        "accessories": [],
        "findings": [f"适配置信度 {fitment['confidence']}，改装前需技师确认"],
        "manual_refs": [f"{hit['document']} / {hit['section']}"],
        "notes": "",
    }
    return reply(json.dumps(body, ensure_ascii=False))


def _analysis_history(messages, tools, timeout):
    return reply(tool_calls=[("customer_history", {"customer_id": "cust_001"})])


def _analysis_metrics(messages, tools, timeout):
    return reply(tool_calls=[("sales_analysis", {"customer_id": "cust_001"})])


def _analysis_report(messages, tools, timeout):
    customer = tool_outputs(messages, "customer_history")[-1]
    analysis = tool_outputs(messages, "sales_analysis")[-1]
    return reply(tool_calls=[("report_generation", {
        "report_type": "customer_analysis",
        "customer_id": "cust_001",
        "customer_name": customer["name"],
        "loyalty_tier": customer["loyalty_tier"],
        "analysis": analysis,
    })])


def _analysis_done(messages, tools, timeout):
    return reply("完成")


SCRIPTS = {
    "nonstandard_technician": [_technician_fitment, _technician_rules, _technician_manual, _technician_prefill],
    "analysis_customer": [_analysis_history, _analysis_metrics, _analysis_report, _analysis_done],
}

# Timestamps and run-specific quote numbers. Only these patterns are masked. Amounts are not.
_RUN_TIME = re.compile(r"INQ-\d+|APP-\d{12}|\d{8}-\d{4}|\d{4}-\d{2}-\d{2}|\d{4}年\d{1,2}月\d{1,2}日|\d{1,2}:\d{2}")


def _mask(value):
    if isinstance(value, str):
        return _RUN_TIME.sub("<time>", value)
    if isinstance(value, dict):
        return {key: _mask(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask(item) for item in value]
    return value


def _llm_disabled(self, prompt):
    raise ConnectionError("LLM disabled for this test")


def _model_disabled(self, messages, tools, timeout_s):
    raise ModelTransportError("agent model disabled for this test")


def run_inquiry(key: str, backend: str) -> dict:
    """Run one inquiry with TOOL_BACKEND set to `backend` and return the comparable parts of its state.

    The patches last only for this run. The MCP backend itself is not closed here, so the next run
    reuses it (shared_tool_backend keeps one instance while the configuration is unchanged).
    """
    spec = INQUIRIES[key]
    mcp_calls: list[str] = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TOOL_BACKEND", backend)
        mp.setenv("DATA_SOURCE", "mock")
        mp.setenv("MCP_SERVER_URL", "")
        mp.setattr(LLMService, "_call_deepseek", _llm_disabled)
        mp.setattr(DeepSeekChatModel, "complete", _model_disabled)
        model = ScriptedModel(list(SCRIPTS.get(key, [])))
        mp.setattr(DeepSeekChatModel, "from_config", staticmethod(lambda: model))
        if backend == "mcp":
            original_call = MCPBackend.call

            def recording_call(self, name, args, timeout_s):
                mcp_calls.append(name)
                return original_call(self, name, args, timeout_s)

            mp.setattr(MCPBackend, "call", recording_call)

        state = process_inquiry(spec.text)
        served_by = type(shared_tool_backend()).__name__

    return _snapshot(state, served_by, mcp_calls, model)


def _line_items(state: dict) -> list[dict]:
    return copy.deepcopy(list(state.get("line_items") or []))


def _snapshot(state: dict, served_by: str, mcp_calls: list[str], model: ScriptedModel) -> dict:
    agent = state.get("agent_output")
    return {
        "served_by": served_by,
        "mcp_calls": mcp_calls,
        # True when the run went through inventory_check (its trace line is written there).
        "reached_inventory": any(line.startswith("库存检查") for line in state["execution_trace"]),
        "model_calls": len(model.calls),
        "routing": {
            "task_type": state["task_type"],
            "mode": state["mode"],
            "route": state["route_decision"],
            "status": state["status"],
            "failure": _mask(state.get("failure")),
            "routing_reasons": list(state["routing_reasons"]),
        },
        "quote": {
            "price_calculation": copy.deepcopy(state.get("price_calculation") or {}),
            "line_items": _line_items(state),
            "final_output": _mask(state.get("final_output") or ""),
        },
        "agent": None if agent is None else {
            "status": agent["status"],
            "kind": agent["kind"],
            "result": _mask(agent["result"]),
            "failure": _mask(agent["failure"]),
            "tool_calls_used": agent["tool_calls_used"],
            "tool_log": [(entry["tool_name"], entry["ok"], entry["error_type"]) for entry in agent["tool_log"]],
            "transitions": [(step["from"], step["to"], step["reason"]) for step in agent["transitions"]],
        },
    }


@pytest.fixture(scope="module")
def runs():
    """Every inquiry on local, then every inquiry on mcp. One MCP backend serves the whole mcp phase.

    The local phase runs first, so the backend changes only once. The fixture closes the backend at
    the end and checks that the MCP server child process is gone.
    """
    before = child_pids()
    started: set[int] = set()
    results: dict[tuple[str, str], dict] = {}
    try:
        for backend in ("local", "mcp"):
            for key in INQUIRIES:
                results[(backend, key)] = run_inquiry(key, backend)
            if backend == "mcp":
                started = child_pids() - before
                assert len(started) == 1, "the mcp phase should run one server process"
        yield results
    finally:
        close_shared_tool_backend()
    assert wait_until_gone(started) == set(), "the MCP server process is still running after close"


@pytest.mark.parametrize("key", list(INQUIRIES))
def test_routing_result_is_the_same_on_both_backends(runs, key):
    spec = INQUIRIES[key]
    local, mcp = runs[("local", key)], runs[("mcp", key)]

    assert local["routing"]["task_type"] == spec.task_type.value
    assert local["routing"]["mode"] == spec.mode
    assert local["routing"]["route"] == spec.route
    assert local["routing"]["status"] == spec.status
    assert local["routing"]["failure"] is None
    assert mcp["routing"] == local["routing"]


@pytest.mark.parametrize("key", list(INQUIRIES))
def test_quoted_amounts_are_the_same_on_both_backends(runs, key):
    local, mcp = runs[("local", key)], runs[("mcp", key)]

    assert mcp["quote"]["price_calculation"] == local["quote"]["price_calculation"]
    assert mcp["quote"]["line_items"] == local["quote"]["line_items"]
    assert mcp["quote"]["final_output"] == local["quote"]["final_output"]
    if INQUIRIES[key].expects_discount:
        # The compared amounts involve a discount: the total discount rate is above zero on both backends.
        assert local["quote"]["price_calculation"]["total_discount_rate"] > 0
        assert mcp["quote"]["price_calculation"]["total_discount_rate"] > 0


# Inquiries that pass the confidence check and reach inventory_check (quote and approval routes).
INVENTORY_KEYS = [
    "standard_quote",
    "standard_quote_bulk_discount",
    "standard_quote_repurchase",
    "multi_part_order",
    "discount_over_redline",
    "discount_within_redline",
]


def test_the_inventory_set_matches_the_inquiries_that_reach_inventory_check(runs):
    reached = sorted(key for key in INQUIRIES if runs[("local", key)]["reached_inventory"])
    assert reached == sorted(INVENTORY_KEYS)


@pytest.mark.parametrize("key", INVENTORY_KEYS)
def test_inventory_check_prices_each_line_item_through_the_mcp_server(runs, key):
    local, mcp = runs[("local", key)], runs[("mcp", key)]
    inventory_calls = mcp["mcp_calls"].count("inventory_pricing")

    # A node that bypasses the backend makes no MCP call here and fails the first assertion.
    assert inventory_calls > 0, "inventory_check made no inventory_pricing call through the MCP backend"
    assert inventory_calls == len(mcp["quote"]["line_items"])
    assert mcp["quote"]["line_items"] == local["quote"]["line_items"]
    assert mcp["quote"]["price_calculation"] == local["quote"]["price_calculation"]


@pytest.mark.parametrize("key", AGENT_KEYS)
def test_agent_tool_log_and_result_are_the_same_on_both_backends(runs, key):
    local, mcp = runs[("local", key)]["agent"], runs[("mcp", key)]["agent"]

    assert local is not None and local["tool_log"], "the agent made no tool calls"
    assert all(ok for _, ok, _ in local["tool_log"])
    assert mcp == local


@pytest.mark.parametrize("key", AGENT_KEYS)
def test_mcp_server_served_every_agent_tool_call(runs, key):
    local, mcp = runs[("local", key)], runs[("mcp", key)]

    assert local["served_by"] == "InProcessToolBackend"
    assert mcp["served_by"] == "MCPBackend"
    assert mcp["mcp_calls"] == [name for name, _, _ in mcp["agent"]["tool_log"]]


def test_the_inquiry_set_covers_every_task_type():
    assert {spec.task_type for spec in INQUIRIES.values()} == set(TaskType)
