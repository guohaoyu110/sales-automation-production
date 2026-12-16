"""Tests for the evaluation report files (task 8.4, Requirement 9.4).

The runs here use the stub agent model and rule extraction, so no test reaches DeepSeek.
The real-model test uses the no_llm_network fixture, which blocks both model clients.
No test checks metric values against a target, because thresholds are not set in this phase.
"""

import copy
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.evaluation import report as report_module
from src.evaluation import runner
from src.utils import config_manager

FAKE_API_KEY = "sk-test-fake-key-0123456789abcdef"
FAKE_MYSQL_URL = "mysql+pymysql://fake_user:fake_password@127.0.0.1:3307/fake_db"
RUN_NAME_PATTERN = re.compile(r"(real|rule)-\d{8}T\d{6}Z")

TOP_LEVEL_KEYS = {
    "sample_source", "cases_file", "run_mode", "run_name", "started_at", "finished_at",
    "extraction_mode", "agent_model_name", "agent_model_mode", "n_cases", "status_by_route",
    "routing_accuracy", "route_label_match", "task_completion_rate", "tool_selection_accuracy",
    "avg_tool_calls_per_case", "latency_ms", "avg_latency_ms_by_task_type", "tokens",
    "thresholds", "thresholds_note", "mismatches", "cases",
}
CASE_KEYS = {
    "id", "inquiry", "expected_task_type", "actual_task_type", "phase1_route", "actual_route",
    "expected_status", "actual_status", "tool_calls", "expected_tools", "called_tools",
    "extraction", "extraction_failure",
}
METRIC_BLOCKS_WITH_N = (
    "routing_accuracy", "route_label_match", "task_completion_rate", "tool_selection_accuracy",
    "avg_tool_calls_per_case", "latency_ms", "tokens",
)


@pytest.fixture(scope="module")
def stub_report():
    return runner.run_evaluation()


def _secrets_absent(texts, secrets):
    for text in texts:
        for secret in secrets:
            assert secret not in text


def test_json_report_has_every_required_key(stub_report, tmp_path):
    json_path, _ = report_module.write_report(stub_report, tmp_path)
    data = json.loads(json_path.read_text(encoding="utf-8"))

    assert TOP_LEVEL_KEYS <= set(data)
    assert data["sample_source"] == runner.SOURCE
    assert data["n_cases"] == 25
    assert data["thresholds"] is None
    assert "not set in this phase" in data["thresholds_note"]
    assert data["cases"], "per-case results must be present"
    for case in data["cases"]:
        assert CASE_KEYS <= set(case)


def test_every_metric_block_carries_its_n(stub_report):
    for name in METRIC_BLOCKS_WITH_N:
        assert "n" in stub_report[name], f"{name} has no N"
    by_type = stub_report["avg_latency_ms_by_task_type"]["by_task_type"]
    assert all("n" in block for block in by_type.values())
    assert sum(block["n"] for block in by_type.values()) == 25


def test_run_metadata_records_utc_times_and_stub_model(stub_report):
    started = datetime.fromisoformat(stub_report["started_at"])
    finished = datetime.fromisoformat(stub_report["finished_at"])
    assert started.utcoffset() == timedelta(0)
    assert finished.utcoffset() == timedelta(0)
    assert finished >= started
    assert stub_report["run_mode"] == "rule"
    assert stub_report["extraction_mode"] == "rule"
    assert stub_report["agent_model_mode"] == "stub"
    assert stub_report["agent_model_name"] == "none"


def test_markdown_has_header_metric_table_and_mismatches_section(stub_report):
    markdown = report_module.render_markdown(stub_report)

    assert markdown.startswith(f"# Offline evaluation report: {stub_report['run_name']}")
    assert runner.SOURCE in markdown
    assert "| Agent model name | none |" in markdown
    assert "| Agent model mode | stub |" in markdown
    assert "| Metric | Value | N |" in markdown
    assert "| Routing accuracy (task type) |" in markdown
    assert "| Tool selection accuracy (cases with expected tools) |" in markdown
    assert "## Per-case results" in markdown
    assert "## Mismatches" in markdown
    assert "not set in this phase" in markdown
    for case in stub_report["cases"]:
        assert f"| {case['id']} | " in markdown


def test_markdown_per_case_table_shows_extraction_failure_as_a_column(stub_report):
    report = copy.deepcopy(stub_report)
    first = report["cases"][0]
    first["extraction_failure"] = {"error_type": "ConnectError", "message": "connection refused | by test"}

    markdown = report_module.render_markdown(report)

    assert "| Extraction failure |" in markdown
    row = next(line for line in markdown.splitlines() if line.startswith(f"| {first['id']} | "))
    assert row.endswith("| ConnectError: connection refused \\| by test |")
    untouched = next(line for line in markdown.splitlines() if line.startswith(f"| {report['cases'][1]['id']} | "))
    assert untouched.endswith("| - |")


def test_markdown_lists_each_mismatch_by_case_id(stub_report):
    report = copy.deepcopy(stub_report)
    report["mismatches"] = [
        {"id": 10, "check": "task_type", "expected": "nonstandard_review", "actual": "standard_quote"},
    ]
    markdown = report_module.render_markdown(report)

    assert "- Case 10: task type. Expected nonstandard_review; actual standard_quote." in markdown


def test_report_file_names_follow_run_name_pattern(stub_report, tmp_path):
    target = tmp_path / "nested" / "reports"
    json_path, md_path = report_module.write_report(stub_report, target)

    assert RUN_NAME_PATTERN.fullmatch(stub_report["run_name"])
    assert stub_report["run_name"].startswith("rule-")
    started = datetime.fromisoformat(stub_report["started_at"])
    assert stub_report["run_name"].endswith(started.strftime("%Y%m%dT%H%M%SZ"))
    assert json_path == target / f"{stub_report['run_name']}.json"
    assert md_path == target / f"{stub_report['run_name']}.md"
    assert json_path.is_file() and md_path.is_file()


def test_write_report_never_overwrites_an_existing_file(stub_report, tmp_path):
    report_module.write_report(stub_report, tmp_path)

    with pytest.raises(FileExistsError):
        report_module.write_report(stub_report, tmp_path)


def test_default_run_without_flag_writes_no_report_file(monkeypatch, tmp_path, capsys):
    reports_dir = tmp_path / "reports"
    monkeypatch.setattr(report_module, "REPORTS_DIR", reports_dir)

    runner.main([])

    assert not reports_dir.exists()
    assert "离线评测摘要" in capsys.readouterr().out


def test_write_report_flag_writes_json_and_markdown(monkeypatch, tmp_path, capsys):
    reports_dir = tmp_path / "reports"
    monkeypatch.setattr(report_module, "REPORTS_DIR", reports_dir)

    runner.main(["--write-report"])

    names = sorted(path.name for path in reports_dir.iterdir())
    assert len(names) == 2
    assert {Path(name).suffix for name in names} == {".json", ".md"}
    assert all(RUN_NAME_PATTERN.fullmatch(Path(name).stem) for name in names)
    assert "报告已写入" in capsys.readouterr().out


def test_stub_run_report_contains_no_api_key_or_mysql_url(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_API_KEY)
    monkeypatch.setenv("MYSQL_URL", FAKE_MYSQL_URL)
    monkeypatch.setattr(config_manager, "_config", None)
    assert config_manager.get_config().llm.api_key == FAKE_API_KEY

    report = runner.run_evaluation()
    json_path, md_path = report_module.write_report(report, tmp_path)

    texts = [json_path.read_text(encoding="utf-8"), md_path.read_text(encoding="utf-8")]
    _secrets_absent(texts, [FAKE_API_KEY, FAKE_MYSQL_URL, "fake_password"])


def test_real_model_report_names_configured_model_and_omits_api_key(monkeypatch, tmp_path, no_llm_network):
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_API_KEY)
    monkeypatch.setenv("MYSQL_URL", FAKE_MYSQL_URL)
    monkeypatch.setenv("OPENAI_MODEL", "test-configured-model")
    monkeypatch.setattr(config_manager, "_config", None)

    report = runner.run_evaluation(real_model=True)
    json_path, md_path = report_module.write_report(report, tmp_path)

    assert report["run_mode"] == "real"
    assert report["extraction_mode"] == "llm"
    assert report["agent_model_mode"] == "real"
    assert report["agent_model_name"] == "test-configured-model"
    assert RUN_NAME_PATTERN.fullmatch(json_path.stem) and json_path.stem.startswith("real-")
    texts = [json_path.read_text(encoding="utf-8"), md_path.read_text(encoding="utf-8")]
    _secrets_absent(texts, [FAKE_API_KEY, FAKE_MYSQL_URL, "fake_password"])


def test_markdown_per_case_table_shows_the_extraction_label(stub_report):
    """The Extraction column sits before the failure column. Follow-up case 4 has no extraction; case 1 ran it."""
    markdown = report_module.render_markdown(stub_report)
    labels = {case["id"]: case["extraction"] for case in stub_report["cases"]}

    assert "| Extraction | Extraction failure |" in markdown
    assert labels[4] == "不适用"
    assert labels[1] == "rule"
    for case_id, label in ((4, "不适用"), (1, "rule")):
        row = next(line for line in markdown.splitlines() if line.startswith(f"| {case_id} | "))
        assert row.endswith(f"| {label} | - |")
