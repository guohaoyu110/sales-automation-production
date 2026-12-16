"""Report files for the offline evaluation (task 8.4, Requirement 9.4).

write_report takes the dict returned by runner.run_evaluation and writes two files under eval/reports/:
- <run_name>.json: the full report, as returned by the runner.
- <run_name>.md: the same content as readable tables.

run_name has the form <mode>-<UTC timestamp>, for example rule-20261215T120000Z or real-20261215T120000Z.
Existing files are never overwritten. No pass or fail value is written: thresholds are not set in this phase.
"""

import json
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

REPORTS_DIR = Path(__file__).resolve().parents[2] / "eval" / "reports"

CHECK_LABELS = {
    "task_type": "task type",
    "route_label": "route label (phase 1)",
    "task_completion": "task completion",
    "tool_selection": "tool selection",
}


def _cell(value: Any) -> str:
    """One Markdown table cell: lists are joined, empty values become '-', and '|' is escaped."""
    if value is None or value == []:
        return "-"
    text = ", ".join(str(item) for item in value) if isinstance(value, (list, tuple)) else str(value)
    text = text.replace("|", "\\|").replace("\n", " ").strip()
    return text or "-"


def _extraction_failure_cell(failure: Optional[Dict[str, Any]]) -> str:
    """'<error type>: <message>' for a case where LLM extraction failed and rules were used, else '-'."""
    if not failure:
        return "-"
    return _cell(f"{failure['error_type']}: {failure['message']}")


def _rate(block: Dict[str, Any]) -> str:
    if block["rate"] is None:
        return "not applicable"
    return f"{block['rate']:.1%} ({block['correct']}/{block['n']})"


def _ms(value: Optional[float]) -> str:
    return "-" if value is None else f"{value:.1f}"


def _agent_outcomes_cell(report: Dict[str, Any]) -> str:
    """'completed / degraded / takeover' counts for the cases that ran an agent (task 8.9)."""
    outcomes = report.get("agent_outcomes") or {}
    return (f"{outcomes.get('completed', 0)} / {outcomes.get('degraded', 0)} / "
            f"{outcomes.get('waiting_takeover', 0)}")


def render_markdown(report: Dict[str, Any]) -> str:
    lines = [f"# Offline evaluation report: {report['run_name']}", ""]
    lines += [
        "| Item | Value |",
        "|---|---|",
        f"| Sample source | {_cell(report['sample_source'])} |",
        f"| Run mode | {_cell(report['run_mode'])} |",
        f"| Extraction mode | {_cell(report['extraction_mode'])} |",
        f"| Agent model mode | {_cell(report['agent_model_mode'])} |",
        f"| Agent model name | {_cell(report['agent_model_name'])} |",
        f"| Completion token limit (LLM_MAX_TOKENS) | {_cell(report.get('completion_token_limit'))} |",
        f"| Started (UTC) | {_cell(report['started_at'])} |",
        f"| Finished (UTC) | {_cell(report['finished_at'])} |",
        f"| Cases | {report['n_cases']} |",
        "| Thresholds | not set in this phase |",
        "",
    ]
    if report["agent_model_mode"] == "stub":
        lines += [
            "The agent model is a stub and is never called, so no agent tool call is made. "
            "The tool selection figures therefore do not describe a real model.",
            "",
        ]

    tokens = report["tokens"]
    extraction_tokens = tokens["extraction_tokens"]
    latency = report["latency_ms"]
    average_calls = report["avg_tool_calls_per_case"]
    lines += [
        "## Metrics",
        "",
        "| Metric | Value | N |",
        "|---|---|---|",
        f"| Routing accuracy (task type) | {_rate(report['routing_accuracy'])} | {report['routing_accuracy']['n']} |",
        f"| Route label match (phase 1) | {_rate(report['route_label_match'])} | {report['route_label_match']['n']} |",
        f"| Task completion rate | {_rate(report['task_completion_rate'])} | {report['task_completion_rate']['n']} |",
        f"| Agent runs: completed / degraded / takeover | {_agent_outcomes_cell(report)} "
        f"| {report.get('agent_outcomes', {}).get('n', 0)} |",
        f"| Tool selection accuracy (cases with expected tools) | {_rate(report['tool_selection_accuracy'])} "
        f"| {report['tool_selection_accuracy']['n']} |",
        f"| Average tool calls per case | {average_calls['value']:.2f} | {average_calls['n']} |",
        f"| Latency p50 (ms, nearest rank) | {_ms(latency['p50'])} | {latency['n']} |",
        f"| Latency p95 (ms, nearest rank) | {_ms(latency['p95'])} | {latency['n']} |",
        f"| Model tokens, prompt / completion | {tokens['prompt_tokens']} / {tokens['completion_tokens']} "
        f"| {tokens['n']} (model call records) |",
        f"| Model call errors | {tokens['model_call_errors']} | {tokens['n']} (model call records) |",
        f"| Extraction tokens | "
        f"{'not recorded' if extraction_tokens is None else extraction_tokens} | "
        f"{'-' if extraction_tokens is None else report['n_cases']} |",
        "",
        "## Average latency by expected task type",
        "",
        "| Task type | Mean latency (ms) | N |",
        "|---|---|---|",
    ]
    for task, block in report["avg_latency_ms_by_task_type"]["by_task_type"].items():
        lines.append(f"| {_cell(task)} | {_ms(block['mean'])} | {block['n']} |")

    lines += [
        "",
        "## Per-case results",
        "",
        "| ID | Inquiry | Expected task type | Actual task type | Expected route | Actual route "
        "| Expected status | Actual status | Agent status | Tool calls | Expected tools | Actual tools "
        "| Extraction | Extraction failure |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for case in report["cases"]:
        lines.append(
            f"| {case['id']} | {_cell(case['inquiry'])} | {_cell(case['expected_task_type'])} "
            f"| {_cell(case['actual_task_type'])} | {_cell(case['phase1_route'])} | {_cell(case['actual_route'])} "
            f"| {_cell(case['expected_status'])} | {_cell(case['actual_status'])} "
            f"| {_cell(case.get('agent_status') or 'no agent')} | {case['tool_calls']} "
            f"| {_cell(case['expected_tools'])} | {_cell(case['called_tools'])} | {_cell(case['extraction'])} "
            f"| {_extraction_failure_cell(case.get('extraction_failure'))} |"
        )

    lines += ["", "## Mismatches", ""]
    if not report["mismatches"]:
        lines.append("No mismatches.")
    for item in report["mismatches"]:
        label = CHECK_LABELS.get(item["check"], item["check"])
        lines.append(
            f"- Case {item['id']}: {label}. Expected {_cell(item['expected'])}; actual {_cell(item['actual'])}."
        )
    return "\n".join(lines) + "\n"


def write_report(report: Dict[str, Any], reports_dir: Optional[Path] = None) -> Tuple[Path, Path]:
    """Write <run_name>.json and <run_name>.md. Returns the two paths.

    Creates the folder if needed. Raises FileExistsError, and writes nothing, if either file already exists.
    """
    target = Path(REPORTS_DIR if reports_dir is None else reports_dir)
    json_path = target / f"{report['run_name']}.json"
    md_path = target / f"{report['run_name']}.md"
    for path in (json_path, md_path):
        if path.exists():
            raise FileExistsError(f"{path} already exists; reports are not overwritten")

    target.mkdir(parents=True, exist_ok=True)
    with json_path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    with md_path.open("x", encoding="utf-8") as handle:
        handle.write(render_markdown(report))
    return json_path, md_path
