"""评测运行器的测试（任务 8.2，扩充到 25 条见任务 8.1）。

- 用例表与 eval_agent.py 的 EVAL_CASES 一致（编号 1–12），期望值与用户确认的表一致。
- 新增的 13 条（编号 13–25）期望值与 eval/expected_cases_v2.md 一致，来源为作者编写的合成样本。
- 默认运行使用规则提取，并且不调用 LLM 或 DeepSeek。
- 端到端：25 条用例跑一遍，检查每个指标的键与 N。不检查指标的具体数值，因为没有目标值。
"""

import json

import httpx

import eval_agent
from src.agent import graph as graph_module
from src.agent import llm_service as llm_service_module
from src.agent.graph import STATUS_BY_ROUTE
from src.agent.llm_service import ExtractionFailure, ExtractionOutcome, LLMService
from src.evaluation import report as report_module
from src.evaluation import runner
from src.evaluation.cases import ANALYSIS_TOOLS, NONSTANDARD_TOOLS, PHASE1_CASES, SOURCE_SYNTHETIC
from src.runtime import model as model_module
from src.runtime.policy import allowed_tools_for
from src.utils import config_manager

# 期望值：(id, 期望任务类型, 期望路由标签)。1–12 为用户确认的第一阶段表，13–25 见 eval/expected_cases_v2.md
APPROVED = [
    (1, "standard_quote", "normal_quote"),
    (2, "standard_quote", "normal_quote"),
    (3, "standard_quote", "normal_quote"),
    (4, "followup", "ask_followup"),
    (5, "followup", "ask_followup"),
    (6, "followup", "ask_followup"),
    (7, "standard_quote", "normal_quote"),
    (8, "discount_approval", "human_approval"),
    (9, "nonstandard_review", "tech_review"),
    (10, "nonstandard_review", "tech_review"),
    (11, "multi_part", "normal_quote"),
    (12, "standard_quote", "normal_quote"),
    (13, "followup", "ask_followup"),
    (14, "multi_part", "normal_quote"),
    (15, "multi_part", "normal_quote"),
    (16, "multi_part", "normal_quote"),
    (17, "discount_approval", "human_approval"),
    (18, "discount_approval", "human_approval"),
    (19, "discount_approval", "normal_quote"),
    (20, "nonstandard_review", "tech_review"),
    (21, "nonstandard_review", "tech_review"),
    (22, "analysis_report", "analysis_report"),
    (23, "analysis_report", "analysis_report"),
    (24, "analysis_report", "analysis_report"),
    (25, "analysis_report", "analysis_report"),
]

METRIC_KEYS = {
    "sample_source", "cases_file", "n_cases", "extraction_mode", "agent_model_name", "agent_model_mode",
    "status_by_route",
    "routing_accuracy", "route_label_match", "task_completion_rate", "tool_selection_accuracy",
    "avg_tool_calls_per_case", "latency_ms", "avg_latency_ms_by_task_type", "tokens",
    "mismatches", "cases",
}


def test_case_table_matches_the_approved_expected_values():
    actual = [(c.id, c.expected_task_type, c.phase1_route) for c in PHASE1_CASES]
    assert actual == APPROVED


def test_case_table_has_25_cases_with_at_least_four_per_task_type():
    assert len(PHASE1_CASES) == 25
    assert [c.id for c in PHASE1_CASES] == list(range(1, 26))
    counts = {}
    for case in PHASE1_CASES:
        counts[case.expected_task_type] = counts.get(case.expected_task_type, 0) + 1
    assert counts == {
        "standard_quote": 5,
        "followup": 4,
        "multi_part": 4,
        "discount_approval": 4,
        "nonstandard_review": 4,
        "analysis_report": 4,
    }


def test_added_cases_are_marked_as_synthetic_author_samples():
    added = [c for c in PHASE1_CASES if c.id >= 13]
    assert len(added) == 13
    assert SOURCE_SYNTHETIC == "作者编写的合成样本"
    assert all(c.source == SOURCE_SYNTHETIC for c in added)


def test_case_table_matches_phase1_eval_file_inputs_and_routes():
    phase1 = {case["id"]: case for case in eval_agent.EVAL_CASES}
    phase1_cases = [c for c in PHASE1_CASES if c.id <= 12]
    assert set(phase1) == {c.id for c in phase1_cases}
    for case in phase1_cases:
        assert phase1[case.id]["inquiry"] == case.inquiry
        assert phase1[case.id]["expected"] == case.phase1_route


def test_agent_cases_have_expected_tools_equal_to_the_policy_allowlist():
    agent_cases = [c for c in PHASE1_CASES if c.expected_tools is not None]
    assert [c.id for c in agent_cases] == [9, 10, 20, 21, 22, 23, 24, 25]
    assert set(NONSTANDARD_TOOLS) == set(allowed_tools_for("nonstandard_review"))
    assert set(ANALYSIS_TOOLS) == set(allowed_tools_for("analysis_report"))
    for case in agent_cases:
        allowlist = {"nonstandard_review": NONSTANDARD_TOOLS, "analysis_report": ANALYSIS_TOOLS}
        assert set(case.expected_tools) == set(allowlist[case.expected_task_type])


def test_expected_terminal_status_comes_from_the_status_map():
    assert STATUS_BY_ROUTE["tech_review"] == "waiting_review"
    assert STATUS_BY_ROUTE["normal_quote"] == "completed"
    assert STATUS_BY_ROUTE["human_approval"] == "waiting_review"
    assert runner.expected_status_for("ask_followup") == "completed"
    assert runner.expected_status_for("analysis_report") == "completed"


def test_default_run_uses_rule_extraction_and_never_calls_a_model(monkeypatch):
    llm_calls, deepseek_calls = [], []

    def no_llm(self, prompt):
        llm_calls.append(prompt)
        raise AssertionError("LLM extraction must not run in the default evaluation")

    def no_deepseek(self, messages, tools, timeout_s):
        deepseek_calls.append(messages)
        raise AssertionError("DeepSeek must not be called in the default evaluation")

    def no_configured_runtime():
        raise AssertionError("default run must not build the configured agent runtime")

    monkeypatch.setattr(LLMService, "_call_deepseek", no_llm)
    monkeypatch.setattr(model_module.DeepSeekChatModel, "complete", no_deepseek)
    monkeypatch.setattr(runner, "default_agent_runtime", no_configured_runtime)
    original_extraction = graph_module.get_llm_service

    report = runner.run_evaluation()

    assert llm_calls == []
    assert deepseek_calls == []
    assert graph_module.get_llm_service is original_extraction  # injection is undone after the run
    # Follow-up and analysis routes never enter the extraction node, so their label is not applicable (task 4.14).
    # The label follows the trace, so it is checked against the route each case actually took, not the expected type.
    not_applicable = {
        row["id"] for row in report["cases"] if row["actual_task_type"] in ("followup", "analysis_report")
    }
    labels = {row["id"]: row["extraction"] for row in report["cases"]}
    assert {4, 22} <= not_applicable
    assert {case_id for case_id, label in labels.items() if label == "不适用"} == not_applicable
    assert {label for case_id, label in labels.items() if case_id not in not_applicable} == {"rule"}


def test_end_to_end_default_run_reports_every_metric_with_its_n(monkeypatch):
    def no_configured_runtime():
        raise AssertionError("default run must not build the configured agent runtime")

    monkeypatch.setattr(runner, "default_agent_runtime", no_configured_runtime)
    report = runner.run_evaluation()

    assert METRIC_KEYS <= set(report)
    assert report["n_cases"] == 25
    assert len(report["cases"]) == 25
    assert report["sample_source"] == runner.SOURCE
    assert report["agent_model_mode"] == "stub"
    assert report["agent_model_name"] == "none"
    assert report["extraction_mode"] == "rule"
    assert report["status_by_route"] == dict(STATUS_BY_ROUTE)

    assert report["routing_accuracy"]["n"] == 25
    assert report["route_label_match"]["n"] == 25
    assert report["task_completion_rate"]["n"] == 25
    assert report["tool_selection_accuracy"]["n"] == 8
    assert report["avg_tool_calls_per_case"]["n"] == 25
    assert report["latency_ms"]["n"] == 25
    assert report["latency_ms"]["p50"] <= report["latency_ms"]["p95"]

    by_type = report["avg_latency_ms_by_task_type"]["by_task_type"]
    assert sum(block["n"] for block in by_type.values()) == 25

    tokens = report["tokens"]
    total_records = sum(len(row["model_calls"]) for row in report["cases"])
    assert tokens["n"] == total_records
    assert tokens["extraction_tokens"] == 0

    summary = runner.format_summary(report)
    assert "N=25" in summary
    assert "N=8" in summary
    assert "rule" in summary


# ---- extraction failures in the per-case record (task 4.13) -----------------------------

FAKE_API_KEY = "sk-test-fake-key-0123456789abcdef"
FAKE_MYSQL_URL = "mysql+pymysql://fake_user:fake_password@127.0.0.1:3307/fake_db"


def test_default_run_has_no_extraction_failure_in_any_case():
    report = runner.run_evaluation()

    assert [row["extraction_failure"] for row in report["cases"]] == [None] * 25


def test_failed_extraction_is_kept_in_its_case_record_and_the_report(monkeypatch, tmp_path):
    target = PHASE1_CASES[0]
    original = runner.RuleExtractor.extract_with_outcome

    def failing_for_target(self, inquiry_text):
        outcome = original(self, inquiry_text)  # the rule fallback still produces the params
        if inquiry_text != target.inquiry:
            return outcome
        return ExtractionOutcome(
            params=outcome.params, mode="rule",
            failure=ExtractionFailure(error_type="ConnectError", message="connection refused by test"),
        )

    monkeypatch.setattr(runner.RuleExtractor, "extract_with_outcome", failing_for_target)

    report = runner.run_evaluation()

    by_id = {row["id"]: row for row in report["cases"]}
    assert by_id[target.id]["extraction_failure"] == {
        "error_type": "ConnectError", "message": "connection refused by test",
    }
    assert all(row["extraction_failure"] is None for row in report["cases"] if row["id"] != target.id)
    json_path, _ = report_module.write_report(report, tmp_path)
    written = json.loads(json_path.read_text(encoding="utf-8"))
    assert written["cases"][0]["extraction_failure"]["error_type"] == "ConnectError"


def test_real_model_run_labels_fallback_cases_and_keeps_no_secret(monkeypatch, tmp_path, no_llm_network):
    """Real-model mode with the network blocked. The LLM request fails with the fake key in its message.

    The agent model is also blocked, so nothing leaves the process. The report must name the fallback
    through the trace, and neither the API key nor MYSQL_URL may appear in it.
    """
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_API_KEY)
    monkeypatch.setenv("MYSQL_URL", FAKE_MYSQL_URL)
    monkeypatch.setattr(config_manager, "_config", None)
    monkeypatch.setattr(llm_service_module, "_llm_service", None)

    def leaky_unreachable(self, prompt):
        raise httpx.ConnectError(f"connection refused; Authorization: Bearer {FAKE_API_KEY}")

    monkeypatch.setattr(LLMService, "_call_deepseek", leaky_unreachable)

    report = runner.run_evaluation(real_model=True)
    json_path, md_path = report_module.write_report(report, tmp_path)

    failed = [row for row in report["cases"] if row["extraction_failure"] is not None]
    assert failed, "the fallback must be recorded for cases that run parameter extraction"
    assert {row["extraction"] for row in failed} == {"rule (fallback)"}
    assert {row["extraction_failure"]["error_type"] for row in failed} == {"ConnectError"}
    texts = [json_path.read_text(encoding="utf-8"), md_path.read_text(encoding="utf-8")]
    for text in texts:
        assert FAKE_API_KEY not in text
        assert FAKE_MYSQL_URL not in text
        assert "fake_password" not in text


# ---- extraction label from the trace (task 4.14) ----------------------------------------

CASE_BY_ID = {case.id: case for case in PHASE1_CASES}
STANDARD_LLM_REPLY = json.dumps(
    {"make": "toyota", "model": "fj40", "year": 1978, "engine": None,
     "part_type": "body_panels", "quantity": 2, "requirements": []},
    ensure_ascii=False,
)


def test_followup_and_analysis_cases_report_not_applicable_in_rule_mode():
    runtime = runner._default_runtime()
    with runner._rule_extraction():
        followup = runner.run_case(CASE_BY_ID[4], runtime, real_model=False)
        analysis = runner.run_case(CASE_BY_ID[22], runtime, real_model=False)

    assert followup["actual_task_type"] == "followup"
    assert analysis["actual_task_type"] == "analysis_report"
    assert followup["extraction"] == "不适用"
    assert analysis["extraction"] == "不适用"


def test_followup_and_analysis_cases_report_not_applicable_in_real_mode(monkeypatch):
    """Neither case enters the extraction node, so the LLM is not called and the label is not applicable."""
    llm_calls = []

    def recording_llm(self, prompt):
        llm_calls.append(prompt)
        return STANDARD_LLM_REPLY

    monkeypatch.setattr(LLMService, "_call_deepseek", recording_llm)
    runtime = runner._default_runtime()  # agent model is UnavailableChatModel, so nothing leaves the process

    followup = runner.run_case(CASE_BY_ID[4], runtime, real_model=True)
    analysis = runner.run_case(CASE_BY_ID[22], runtime, real_model=True)

    assert followup["extraction"] == "不适用"
    assert analysis["extraction"] == "不适用"
    assert llm_calls == []


def test_standard_case_that_runs_extraction_reports_llm_in_real_mode(monkeypatch):
    monkeypatch.setattr(LLMService, "_call_deepseek", lambda self, prompt: STANDARD_LLM_REPLY)

    row = runner.run_case(CASE_BY_ID[1], runner._default_runtime(), real_model=True)

    assert row["actual_task_type"] == "standard_quote"
    assert row["extraction_failure"] is None
    assert row["extraction"] == "llm"


def test_field_issue_is_recorded_but_is_not_labelled_as_a_fallback():
    """Task 4.15: a list of non-strings is a failure event with extraction_mode "llm". The model's params were kept,
    so the case is labelled "llm", not "rule (fallback)". A rule fallback event still counts as a fallback."""
    field_issue = {"kind": "failure", "node": "parameter_extraction", "error_type": "FieldTypeError",
                   "message": "make 是列表，但其中没有非空字符串，已视为缺失", "extraction_mode": "llm"}
    rule_fallback = {"kind": "failure", "node": "parameter_extraction", "error_type": "ConnectError",
                     "message": "connection refused", "extraction_mode": "rule"}

    assert runner.extraction_failure_of([field_issue]) is not None
    assert runner.extraction_fell_back([field_issue]) is False
    assert runner.extraction_fell_back([rule_fallback]) is True


def _stub_nonstandard_run(monkeypatch, agent_status):
    """process_inquiry stub for case 9: the workflow reaches waiting_review, and the agent has the given status."""
    def fake_process(inquiry, agent_runtime=None):
        return {
            "task_type": "nonstandard_review", "route_decision": "tech_review", "status": "waiting_review",
            "trace_events": [], "failure": None,
            "agent_output": {"status": agent_status, "tool_log": [], "model_calls": [], "tool_calls_used": 6},
        }

    monkeypatch.setattr(runner, "process_inquiry", fake_process)
    case = next(c for c in PHASE1_CASES if c.id == 9)
    return runner.run_case(case, None, real_model=False)


def test_degraded_agent_run_is_not_counted_as_completed(monkeypatch):
    row = _stub_nonstandard_run(monkeypatch, "degraded")

    assert row["agent_status"] == "degraded"
    assert row["completion"] == "degraded"
    assert row["task_completed"] is False
    mismatch = [item for item in runner._mismatches(row) if item["check"] == "task_completion"]
    assert mismatch == [{"id": 9, "check": "task_completion", "expected": "waiting_review",
                         "actual": "waiting_review (agent degraded)"}]


def test_completed_agent_run_counts_as_completed(monkeypatch):
    row = _stub_nonstandard_run(monkeypatch, "completed")

    assert row["completion"] == "completed"
    assert row["task_completed"] is True


def test_agent_outcomes_count_completed_degraded_and_takeover(monkeypatch):
    degraded = _stub_nonstandard_run(monkeypatch, "degraded")
    completed = _stub_nonstandard_run(monkeypatch, "completed")
    takeover = _stub_nonstandard_run(monkeypatch, "waiting_takeover")

    summary = runner.summarize([degraded, completed, takeover], extraction_mode="rule",
                               agent_model_name="none", agent_model_mode="stub")

    assert summary["agent_outcomes"] == {
        "definition": summary["agent_outcomes"]["definition"],
        "n": 3, "completed": 1, "degraded": 1, "waiting_takeover": 1,
    }
    assert summary["task_completion_rate"]["correct"] == 1
