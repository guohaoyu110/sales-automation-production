"""Run path label, Agent detail panel and deterministic-step wording on the Streamlit page (task 4.17).

Validates: Requirements 1.4, 2.6, 8.5

The page runs through streamlit.testing AppTest, the same way tests/test_key_config.py does. No model is called:
- phase-1 extraction replies come from a scripted _call_deepseek, so the real JSON parser runs on them;
- the technician assistant's model is a ScriptedModel, and its tools are the real tools over MockDataSource.
"""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Block

import src.agent.graph as graph_module
from src.agent.llm_service import LLMService
from src.agent.output_display import (
    AGENT_NO_CHANGE_LINE,
    RUN_PATH_ANALYSIS,
    RUN_PATH_TECH_ASSIST,
    RUN_PATH_WORKFLOW,
    agent_tool_rows,
    agent_transition_line,
    run_path_label,
)
from src.datasource.mock import MockDataSource
from src.runtime.assistants import AgentRuntime
from src.runtime.model import ModelServerError
from src.runtime.policy import AgentPolicy
from src.runtime.subgraph import STATUS_COMPLETED
from src.runtime.tool_invoker import InProcessToolBackend, as_invoker
from runtime_support import FakeClock, ScriptedModel, reply, tool_outputs

pytestmark = pytest.mark.usefixtures("no_llm_network")

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Scenario names and inquiry texts as app.py defines them. The button key is "btn_" plus the name.
SCENARIO_1 = "场景1: 标准报价"
SCENARIO_3 = "场景3: 批量采购折扣审批"
SCENARIO_4 = "场景4: 非标改装兼容性"

# Phase-1 extraction replies. The rule-based fallback cannot read the vehicle model from these texts.
EXTRACTION_BY_SCENARIO = {
    SCENARIO_1: {"make": "toyota", "model": "fj40", "year": 1978, "engine": None,
                 "part_type": "body_panels", "quantity": 2, "requirements": []},
    SCENARIO_3: {"make": "toyota", "model": "fj40", "year": 1978, "engine": None,
                 "part_type": "body_panels", "quantity": 20, "requirements": []},
    SCENARIO_4: {"make": "toyota", "model": "fj60", "year": 1985, "engine": "LS3 V8",
                 "part_type": "radiator", "quantity": 1, "requirements": []},
}

APPROVAL_CAPTION = "提交审批结论后，系统会按选定的成交价生成正式报价单。"
CONFIRM_CAPTION = "技师确认可安装后，系统会按选定零件继续执行库存、价格、折扣检查，并生成正式报价单。"
CONFIRM_SUCCESS = "系统已按技师确认的零件完成库存、价格和折扣检查，生成正式报价单。"
APPROVAL_INFO_TAIL = "系统已继续处理并生成最终输出"


# ---- scripted model replies -----------------------------------------------------

def _lookup_step(messages, tools, timeout):
    return reply(tool_calls=[("modification_lookup", {"make": "toyota", "model": "fj60"})])


def _manual_step(messages, tools, timeout):
    return reply(tool_calls=[("manual_search", {"query": "LS3 散热器 转接水管"})])


def _prefill_step(messages, tools, timeout):
    hits = tool_outputs(messages, "manual_search")[-1]["hits"]
    hit = next(h for h in hits if "RAD-LS3-FJ60" in h["snippet"])
    body = {
        "main_part": "RAD-LS3-FJ60",
        "accessories": [],
        "findings": ["已知 LS3 V8 换装记录，标准件需人工确认"],
        "manual_refs": [f"{hit['document']} / {hit['section']}"],
        "notes": "",
    }
    return reply(json.dumps(body, ensure_ascii=False))


# ---- page helpers ----------------------------------------------------------------

def script_extraction(monkeypatch, scenario: str) -> None:
    text = json.dumps(EXTRACTION_BY_SCENARIO[scenario], ensure_ascii=False)
    monkeypatch.setattr(LLMService, "_call_deepseek", lambda self, prompt: text)


def script_agent(monkeypatch, script) -> ScriptedModel:
    clock = FakeClock()
    model = ScriptedModel(script)
    runtime = AgentRuntime(
        model=model,
        invoke_tool=as_invoker(InProcessToolBackend(MockDataSource()), 10.0),
        policy=AgentPolicy(),
        clock=clock,
        sleep=clock.sleep,
    )
    monkeypatch.setattr(graph_module, "default_agent_runtime", lambda: runtime)
    return model


def open_scenario(monkeypatch, scenario: str, agent_script=()) -> tuple[AppTest, ScriptedModel]:
    script_extraction(monkeypatch, scenario)
    model = script_agent(monkeypatch, list(agent_script))
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=60).run()
    at.button(key=f"btn_{scenario}").click().run()
    assert not at.exception
    return at, model


def run_path_labels(at: AppTest) -> list[str]:
    return [info.value for info in at.info if info.value.startswith("**本次路径")]


def captions(at: AppTest) -> list[str]:
    return [caption.value for caption in at.caption]


def tool_tables(at: AppTest) -> list:
    return [table.value for table in at.get("arrow_table") if "工具" in table.value.columns]


def expander_count(at: AppTest) -> int:
    def walk(block):
        for child in block.children.values():
            if isinstance(child, Block):
                if child.type == "expandable" and "Agent 详情" in child.proto.expandable.label:
                    yield child
                yield from walk(child)

    return sum(1 for _ in walk(at.main))


def button(at: AppTest, label_prefix: str):
    return next(b for b in at.button if b.label.startswith(label_prefix))


def submit_form(at: AppTest, label_prefix: str) -> None:
    """Submit a review form. The app calls st.rerun() there, and AppTest keeps the tree of the
    interrupted run until the next run, so one more run shows the page after the review."""
    button(at, label_prefix).click().run()
    at.run()
    assert not at.exception


# ---- unit tests: label, transition line and tool rows ----------------------------

def test_label_is_workflow_when_no_agent_ran():
    assert run_path_label({"route_decision": "normal_quote", "agent_output": None}) == RUN_PATH_WORKFLOW
    assert run_path_label({"route_decision": "human_approval"}) == RUN_PATH_WORKFLOW


def test_label_names_the_technician_assistant_when_it_ran():
    state = {"route_decision": "tech_review", "agent_output": {"status": "completed"}}

    assert run_path_label(state) == RUN_PATH_TECH_ASSIST


def test_label_keeps_the_assistant_after_the_technician_confirms_the_quote():
    # After confirmation the route is normal_quote, but the assistant ran for this case.
    state = {"route_decision": "normal_quote", "agent_output": {"status": "completed"}}

    assert run_path_label(state) == RUN_PATH_TECH_ASSIST


def test_label_is_customer_analysis_for_the_analysis_route():
    state = {"route_decision": "analysis_report", "agent_output": {"status": "degraded"}}

    assert run_path_label(state) == RUN_PATH_ANALYSIS


def test_transition_line_lists_nodes_in_entry_order():
    transitions = [
        {"from": None, "to": "agent_model", "reason": "run_started"},
        {"from": "agent_model", "to": "tool_exec", "reason": "tool_calls_present"},
        {"from": "tool_exec", "to": "agent_model", "reason": "tool_results_appended"},
        {"from": "agent_model", "to": "finalize", "reason": "final_output_valid"},
    ]

    assert agent_transition_line(transitions) == "agent_model → tool_exec → agent_model → finalize"
    assert agent_transition_line([]) == "无"


def test_tool_rows_have_one_row_per_log_entry_with_the_failure_type():
    tool_log = [
        {"seq": 1, "tool_name": "fitment_lookup", "ok": True, "error_type": None, "duration_ms": 1.5, "phase": "agent"},
        {"seq": 2, "tool_name": "manual_search", "ok": False, "error_type": "ToolTimeout",
         "duration_ms": 10000.0, "phase": "degrade"},
    ]

    rows = agent_tool_rows(tool_log)

    assert len(rows) == len(tool_log)
    assert rows[0]["工具"] == "fitment_lookup" and rows[0]["结果"] == "成功" and rows[0]["错误类型"] == "—"
    assert rows[1]["结果"] == "失败" and rows[1]["错误类型"] == "ToolTimeout" and rows[1]["来源"] == "降级模板"


# ---- AppTest: the page ----------------------------------------------------------

def test_standard_quote_shows_workflow_label_and_no_agent_panel(monkeypatch):
    at, model = open_scenario(monkeypatch, SCENARIO_1)

    assert run_path_labels(at) == ["**本次路径：工作流**"]
    assert expander_count(at) == 0
    assert AGENT_NO_CHANGE_LINE not in captions(at)
    assert model.calls == []


def test_tech_review_shows_agent_label_and_a_panel_that_matches_agent_output(monkeypatch):
    at, model = open_scenario(monkeypatch, SCENARIO_4, [_lookup_step, _manual_step, _prefill_step])

    assert run_path_labels(at) == ["**本次路径：工作流 + Agent（技师复核助手）**"]
    agent_output = at.session_state["current_result"]["result"]["agent_output"]
    assert agent_output["status"] == STATUS_COMPLETED
    assert expander_count(at) == 1
    assert "**状态**：完成（耗时" in " ".join(m.value for m in at.markdown)

    tables = tool_tables(at)
    assert len(tables) == 1
    assert len(tables[0]) == len(agent_output["tool_log"]) == 2
    assert list(tables[0]["工具"]) == ["modification_lookup", "manual_search"]
    assert all(value == "成功" for value in tables[0]["结果"])

    transition_text = "**状态迁移**：agent_model → tool_exec → agent_model → tool_exec → agent_model → finalize"
    assert transition_text in [m.value for m in at.markdown]
    assert agent_transition_line(agent_output["transitions"]) == transition_text.split("：", 1)[1]
    assert AGENT_NO_CHANGE_LINE in captions(at)
    assert len(model.calls) == 3


def test_degraded_assistant_shows_degraded_status_and_says_no_tool_was_called(monkeypatch):
    at, _ = open_scenario(monkeypatch, SCENARIO_4, [ModelServerError("503")] * 3)

    assert run_path_labels(at) == ["**本次路径：工作流 + Agent（技师复核助手）**"]
    assert expander_count(at) == 1
    assert "**状态**：降级（耗时" in " ".join(m.value for m in at.markdown)
    assert tool_tables(at) == []
    assert "本次没有工具调用" in [i.value for i in at.info]


def test_approval_page_wording_has_no_agent_word(monkeypatch):
    at, _ = open_scenario(monkeypatch, SCENARIO_3)

    assert run_path_labels(at) == ["**本次路径：工作流**"]
    assert APPROVAL_CAPTION in captions(at)
    assert all("Agent" not in text for text in captions(at) if "正式报价单" in text)

    submit_form(at, "✅ 提交审批")

    review_lines = [i.value for i in at.info if "人工节点" in i.value]
    assert len(review_lines) == 1
    assert APPROVAL_INFO_TAIL in review_lines[0]
    assert "Agent" not in review_lines[0]
    quote_texts = [s.value for s in at.success if "正式报价单" in s.value]
    assert quote_texts and all("Agent" not in text for text in quote_texts)


def test_technician_confirmation_wording_has_no_agent_word(monkeypatch):
    at, _ = open_scenario(monkeypatch, SCENARIO_4, [_lookup_step, _manual_step, _prefill_step])

    assert CONFIRM_CAPTION in captions(at)

    submit_form(at, "✅ 提交复核结论")

    confirm_texts = [s.value for s in at.success if CONFIRM_SUCCESS in s.value]
    assert len(confirm_texts) == 1
    assert "Agent" not in confirm_texts[0]
    # The assistant still ran for this case, so the label keeps it after confirmation.
    assert run_path_labels(at) == ["**本次路径：工作流 + Agent（技师复核助手）**"]
