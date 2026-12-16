"""Source labels on the technician form and the customer analysis report (task 4.18).

Validates: Requirements 6.5, 8.5

- The technician form title says whether the Agent prefill was used. Each prefilled code is listed with
  the successful tools whose output contained it (agent_output result.code_sources).
- A degraded assistant gives the system-default title and shows the reason above the form.
- The analysis report names the three tools in call order and labels the source of each number.

The page runs through AppTest with the helpers from tests/test_run_path_display.py. No model is called.
"""

import json

import pytest
from streamlit.testing.v1 import AppTest

from src.agent.output_display import (
    ANALYSIS_SOURCE_ROWS,
    TECH_FORM_TITLE_AGENT,
    TECH_FORM_TITLE_DEFAULT,
    analysis_tool_line,
    technician_degradation_reason,
    technician_prefill_completed,
    technician_source_rows,
)
from src.runtime.model import ModelServerError
from runtime_support import reply, tool_outputs
from test_run_path_display import (
    PROJECT_ROOT,
    SCENARIO_4,
    _lookup_step,
    _manual_step,
    button,
    open_scenario,
    script_agent,
)

pytestmark = pytest.mark.usefixtures("no_llm_network")

ANALYSIS_INQUIRY = "请分析客户 B204 的采购情况"


# ---- scripted model replies -----------------------------------------------------

def _two_code_prefill_step(messages, tools, timeout):
    """Prefills the radiator (main part) and the hose kit (accessory). Both codes are in the manual hits."""
    hits = tool_outputs(messages, "manual_search")[-1]["hits"]
    hit = next(h for h in hits if "RAD-LS3-FJ60" in h["snippet"])
    body = {
        "main_part": "RAD-LS3-FJ60",
        "accessories": ["HOSE-LS3-ADPT"],
        "findings": ["已知 LS3 V8 换装记录，标准件需人工确认"],
        "manual_refs": [f"{hit['document']} / {hit['section']}"],
        "notes": "",
    }
    return reply(json.dumps(body, ensure_ascii=False))


def _history_step(messages, tools, timeout):
    return reply(tool_calls=[("customer_history", {"customer_id": "B204"})])


def _analysis_step(messages, tools, timeout):
    return reply(tool_calls=[("sales_analysis", {"customer_id": "B204"})])


def _report_step(messages, tools, timeout):
    customer = tool_outputs(messages, "customer_history")[-1]
    analysis = tool_outputs(messages, "sales_analysis")[-1]
    args = {
        "report_type": "customer_analysis",
        "customer_id": "B204",
        "customer_name": customer["name"],
        "loyalty_tier": customer["loyalty_tier"],
        "analysis": analysis,
    }
    return reply(tool_calls=[("report_generation", args)])


def _closing_step(messages, tools, timeout):
    return reply("完成")


# ---- page helpers ----------------------------------------------------------------

def subheaders(at: AppTest) -> list[str]:
    return [subheader.value for subheader in at.subheader]


def tables_with_column(at: AppTest, column: str) -> list:
    return [table.value for table in at.get("arrow_table") if column in table.value.columns]


def source_rows(at: AppTest) -> list[dict]:
    """The 配件代码 → 来源工具 table of the technician form. Fails if there is not exactly one."""
    tables = tables_with_column(at, "配件代码")
    assert len(tables) == 1
    return tables[0].to_dict("records")


def open_analysis(monkeypatch, agent_script) -> AppTest:
    """Runs the customer analysis through the custom inquiry box, as a user would."""
    script_agent(monkeypatch, list(agent_script))
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=60).run()
    at.text_area[0].input(ANALYSIS_INQUIRY).run()
    button(at, "运行自定义测试").click().run()
    assert not at.exception
    return at


# ---- unit tests: the helpers that the page uses ---------------------------------

def test_completed_prefill_has_no_degradation_reason_and_one_row_per_code():
    state = {
        "agent_output": {
            "status": "completed",
            "result": {
                "kind": "technician_prefill",
                "main_part": "A-1",
                "accessories": ["B-2"],
                "code_sources": {"A-1": ["fitment_lookup"], "B-2": ["manual_search", "fitment_lookup"]},
            },
        },
    }

    assert technician_prefill_completed(state)
    assert technician_degradation_reason(state) is None
    assert technician_source_rows(state) == [
        {"配件代码": "A-1", "建议用途": "主零件", "来源工具": "fitment_lookup"},
        {"配件代码": "B-2", "建议用途": "配件", "来源工具": "manual_search、fitment_lookup"},
    ]


def test_degradation_reason_is_the_recorded_failure_and_no_rows_are_shown():
    state = {
        "agent_output": {
            "status": "degraded",
            "result": {"kind": "technician_work_order"},
            "failure": {"node": "agent_model", "error_type": "ModelTimeout", "message": "no response"},
        },
        "execution_trace": ["Agent 迁移: 开始 → agent_model（run_started）"],
    }

    assert not technician_prefill_completed(state)
    assert technician_degradation_reason(state) == "ModelTimeout（节点 agent_model）：no response"
    assert technician_source_rows(state) == []


def test_degradation_reason_without_a_recorded_failure_is_the_first_failure_trace_line():
    state = {
        "agent_output": {"status": "degraded", "failure": None, "result": None},
        "execution_trace": [
            "Agent 迁移: 开始 → agent_model（run_started）",
            "技师复核助手（agent）：降级为技师工单（需人工复核），工具调用 0 次，2 次状态迁移",
        ],
    }

    assert technician_degradation_reason(state) == "技师复核助手（agent）：降级为技师工单（需人工复核），工具调用 0 次，2 次状态迁移"


def test_analysis_tool_line_lists_each_tool_once_in_call_order():
    tool_log = [
        {"seq": 1, "tool_name": "customer_history", "phase": "agent"},
        {"seq": 2, "tool_name": "sales_analysis", "phase": "agent"},
        {"seq": 3, "tool_name": "customer_history", "phase": "agent"},
        {"seq": 4, "tool_name": "report_generation", "phase": "agent"},
    ]

    assert analysis_tool_line({"tool_log": tool_log}) == (
        "本次调用的工具（按调用顺序）：customer_history → sales_analysis → report_generation"
    )
    assert analysis_tool_line({"tool_log": []}) == "本次没有调用工具"


def test_analysis_source_labels_put_order_count_and_amount_on_sales_analysis():
    labels = {row["报告中的内容"]: row["来源工具"] for row in ANALYSIS_SOURCE_ROWS}

    assert labels["订单数"] == "sales_analysis"
    assert labels["累计金额"] == "sales_analysis"


# ---- AppTest: the technician form -------------------------------------------------

def test_prefill_with_two_codes_shows_the_agent_title_and_a_source_tool_for_each(monkeypatch):
    at, _ = open_scenario(monkeypatch, SCENARIO_4, [_lookup_step, _manual_step, _two_code_prefill_step])

    agent_output = at.session_state["current_result"]["result"]["agent_output"]
    assert agent_output["status"] == "completed"
    assert TECH_FORM_TITLE_AGENT in subheaders(at)
    assert TECH_FORM_TITLE_DEFAULT not in subheaders(at)
    assert [w.value for w in at.warning if w.value.startswith("降级原因")] == []

    recorded = agent_output["result"]["code_sources"]
    assert recorded == {"RAD-LS3-FJ60": ["manual_search"], "HOSE-LS3-ADPT": ["manual_search"]}
    assert source_rows(at) == [
        {"配件代码": "RAD-LS3-FJ60", "建议用途": "主零件", "来源工具": "manual_search"},
        {"配件代码": "HOSE-LS3-ADPT", "建议用途": "配件", "来源工具": "manual_search"},
    ]


def test_degraded_assistant_shows_the_default_title_and_the_reason_above_the_form(monkeypatch):
    at, _ = open_scenario(monkeypatch, SCENARIO_4, [ModelServerError("503")] * 3)

    assert TECH_FORM_TITLE_DEFAULT in subheaders(at)
    assert TECH_FORM_TITLE_AGENT not in subheaders(at)
    reasons = [w.value for w in at.warning if w.value.startswith("降级原因")]
    assert reasons == ["降级原因：ModelServerError（节点 agent_model）：503"]
    assert tables_with_column(at, "配件代码") == []

    # The fallback values are the phase-1 defaults, as before.
    main = next(s for s in at.selectbox if s.label.startswith("确认可用的主零件"))
    assert main.value.startswith("RAD-LS3-FJ60")


# ---- AppTest: the customer analysis report ----------------------------------------

def test_analysis_report_names_the_three_tools_and_labels_order_count_and_amount(monkeypatch):
    at = open_analysis(monkeypatch, [_history_step, _analysis_step, _report_step, _closing_step])

    result = at.session_state["current_result"]["result"]
    assert result["route_decision"] == "analysis_report"
    assert result["agent_output"]["status"] == "completed"

    captions = [c.value for c in at.caption]
    assert "本次调用的工具（按调用顺序）：customer_history → sales_analysis → report_generation" in captions

    tables = tables_with_column(at, "报告中的内容")
    assert len(tables) == 1
    labels = {row["报告中的内容"]: row["来源工具"] for row in tables[0].to_dict("records")}
    assert labels["订单数"] == "sales_analysis"
    assert labels["累计金额"] == "sales_analysis"
    assert labels["客户名称、客户等级"] == "customer_history"


def test_degraded_analysis_says_the_metrics_came_from_the_degrade_calls(monkeypatch):
    at = open_analysis(monkeypatch, [ModelServerError("503")] * 3)

    result = at.session_state["current_result"]["result"]
    assert result["agent_output"]["status"] == "degraded"
    captions = [c.value for c in at.caption]
    assert "指标来自降级步骤调用的 customer_history 和 sales_analysis。" in captions
    assert "本次调用的工具（按调用顺序）：customer_history → sales_analysis → report_generation" in captions
