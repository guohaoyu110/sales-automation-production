"""Customer-analysis agent (task 4.6).

Validates: Requirements 1.3, 2.2, 3.3, 3.4, 6.2, 6.3

The model is scripted. Its report_generation arguments are built from the customer_history and
sales_analysis results it received, the way a model would copy them. The tools are real.
"""

import ast
from pathlib import Path

import pytest

from numeric_check import leaf_numbers, numbers_in_output, printed_numbers
from src.runtime import degrade
from src.runtime.assistants import ANALYSIS_SYSTEM_PROMPT, run_customer_analysis
from src.runtime.model import ModelServerError
from runtime_support import FakeClock, ScriptedModel, ToolRecorder, reply, tool_outputs


def _history_step(customer_id):
    return lambda messages, tools, timeout: reply(tool_calls=[("customer_history", {"customer_id": customer_id})])


def _analysis_step(customer_id):
    return lambda messages, tools, timeout: reply(tool_calls=[("sales_analysis", {"customer_id": customer_id})])


def _report_step(customer_id):
    def step(messages, tools, timeout):
        customer = tool_outputs(messages, "customer_history")[-1]
        analysis = tool_outputs(messages, "sales_analysis")[-1]
        args = {
            "report_type": "customer_analysis",
            "customer_id": customer_id,
            "customer_name": customer["name"],
            "loyalty_tier": customer["loyalty_tier"],
            "analysis": analysis,
        }
        return reply(tool_calls=[("report_generation", args)])
    return step


def _closing_step(messages, tools, timeout):
    return reply("完成")


def full_script(customer_id):
    return [_history_step(customer_id), _analysis_step(customer_id), _report_step(customer_id), _closing_step]


def run(customer_id, script, *, invoker=None, policy=None):
    clock = FakeClock()
    model = ScriptedModel(script)
    invoker = invoker or ToolRecorder()
    result = run_customer_analysis(
        customer_id, f"请分析客户 {customer_id} 的采购情况",
        model=model, invoke_tool=invoker, policy=policy, clock=clock, sleep=clock.sleep,
    )
    return result, model, invoker


def test_system_prompt_names_the_three_allowed_tools():
    for name in ("customer_history", "sales_analysis", "report_generation"):
        assert name in ANALYSIS_SYSTEM_PROMPT


@pytest.mark.parametrize(
    "customer_id, name, order_count",
    [("B204", "Apex Off-Road", 2), ("cust_001", "John Smith", 2), ("cust_003", "Michael Chen", 1)],
)
def test_report_comes_from_report_generation_and_uses_tool_numbers(customer_id, name, order_count):
    result, model, invoker = run(customer_id, full_script(customer_id))

    assert result.status == "completed"
    assert invoker.calls == ["customer_history", "sales_analysis", "report_generation"]
    assert result.result["kind"] == "customer_report"
    assert result.result["report_type"] == "customer_analysis"
    assert f"{name}（{customer_id}）" in result.result["content"]
    assert f"订单数：{order_count}" in result.result["content"]
    assert result.tool_calls_used == 3
    assert [t["to"] for t in result.transitions] == [
        "agent_model", "tool_exec", "agent_model", "tool_exec", "agent_model",
        "tool_exec", "agent_model", "finalize",
    ]


def test_b204_report_numbers_match_the_sales_analysis_tool():
    result, _, _ = run("B204", full_script("B204"))

    # Non-cancelled orders in mock_data: 2043.47 + 1350.00
    assert "累计金额：$3,393.47" in result.result["content"]


def test_model_sees_only_the_analysis_tools():
    _, model, _ = run("B204", full_script("B204"))

    assert set(model.calls[0]["tools"]) == {"customer_history", "sales_analysis", "report_generation"}


def test_call_outside_the_analysis_allowlist_is_not_executed():
    def stray(messages, tools, timeout):
        return reply(tool_calls=[("fitment_lookup", {
            "make": "toyota", "model": "fj40", "year": 1978, "part_type": "body_panels"})])

    result, _, invoker = run("B204", [stray] + full_script("B204"))

    assert "fitment_lookup" not in invoker.calls
    assert result.tool_log[0]["error_type"] == "ToolNotAllowed"
    assert result.status == "completed"


def test_failure_after_sales_analysis_degrades_to_a_metrics_only_report():
    script = full_script("B204")[:2] + [ModelServerError("503"), ModelServerError("503"), ModelServerError("503")]
    result, _, _ = run("B204", script)

    assert result.status == "degraded"
    assert result.result["kind"] == "customer_report_degraded"
    assert "降级说明" in result.result["content"]
    assert "累计金额：$3,393.47" in result.result["content"]


def test_closing_text_without_a_report_goes_to_takeover_when_the_customer_is_unknown():
    # The degrade step looks the customer up itself. For an unknown customer there is no data, so no report.
    result, _, invoker = run("NO-SUCH", [_closing_step])

    assert result.status == "waiting_takeover"
    assert result.result is None
    assert result.failure["error_type"] == "OutputValidationError"
    assert result.takeover["inquiry_text"] == "请分析客户 NO-SUCH 的采购情况"
    assert invoker.calls == ["customer_history"]
    assert last_reason(result, "takeover") == "customer_not_found"


def test_closing_text_without_a_report_degrades_when_sales_data_exists():
    script = full_script("B204")[:2] + [_closing_step]
    result, _, _ = run("B204", script)

    assert result.status == "degraded"
    assert result.failure["error_type"] == "OutputValidationError"
    assert result.result["kind"] == "customer_report_degraded"


def test_unknown_customer_goes_to_takeover():
    script = [_history_step("NO-SUCH"), ModelServerError("503"), ModelServerError("503"), ModelServerError("503")]
    result, _, _ = run("NO-SUCH", script)

    assert result.status == "waiting_takeover"
    assert result.takeover["state_before"] == "degrade_failed"


# ---- 6.2 and 6.3: the degrade step when the model fails (task 4.11) ---------------
#
# The model fails before any tool call in these tests. The degrade step must then read the customer's
# data itself, through the same invoker, and build the report from those outputs only.

def model_down():
    """Three model errors: the first call and its two retries all fail."""
    return [ModelServerError("503")] * 3


def last_reason(result, to_node: str) -> str:
    return [t["reason"] for t in result.transitions if t["to"] == to_node][-1]


class FailingTool(ToolRecorder):
    """The real tools, except that one named tool raises, as a broken data source would."""

    def __init__(self, failing: str) -> None:
        super().__init__()
        self.failing = failing

    def __call__(self, name, args):
        if name == self.failing:
            self.calls.append(name)
            raise RuntimeError("data source unavailable")
        return super().__call__(name, args)


def test_model_failure_degrades_to_a_metrics_report_without_asking_the_model_again():
    result, model, invoker = run("B204", model_down())

    assert result.status == "degraded"
    assert result.failure["error_type"] == "ModelServerError"
    assert result.result["kind"] == "customer_report_degraded"
    assert result.result["degraded"] is True
    content = result.result["content"]
    assert "降级说明" in content
    assert "订单数：2" in content
    assert "累计金额：$3,393.47" in content
    assert invoker.calls == ["customer_history", "sales_analysis", "report_generation"]
    assert len(model.calls) == 3  # the failed call and its two retries; the degrade step makes no model call
    assert result.tool_calls_used == 0  # the agent made no tool call
    assert {entry["phase"] for entry in result.tool_log} == {"degrade"}
    assert last_reason(result, "degrade") == "model_failed"
    assert all(t["to"] != "takeover" for t in result.transitions)


def test_degraded_report_prints_only_numbers_from_the_sales_analysis_output():
    result, _, _ = run("B204", model_down())

    analysis = next(r.output for r in result.tool_results if r.tool_name == "sales_analysis")
    allowed = numbers_in_output(leaf_numbers(analysis))
    assert printed_numbers(result.result["content"]) <= allowed


def test_unknown_customer_when_the_model_fails_goes_to_takeover_with_no_report():
    result, _, invoker = run("NO-SUCH", model_down())

    assert result.status == "waiting_takeover"
    assert result.result is None
    assert result.takeover["degrade"] == "customer_history: NO-SUCH not found"
    assert result.takeover["reason"] == "customer_not_found"
    assert invoker.calls == ["customer_history"]  # no sales_analysis or report_generation after not-found
    # The takeover reason is in the trace as the transition into the takeover node.
    reasons = [e["reason"] for e in result.trace if e["kind"] == "transition" and e["to"] == "takeover"]
    assert reasons == ["customer_not_found"]


def test_sales_analysis_error_when_the_model_fails_goes_to_takeover():
    invoker = FailingTool("sales_analysis")
    result, _, _ = run("B204", model_down(), invoker=invoker)

    assert result.status == "waiting_takeover"
    assert result.result is None
    assert invoker.calls == ["customer_history", "sales_analysis"]
    assert [(e["tool_name"], e["ok"], e["error_type"]) for e in result.tool_log] == [
        ("customer_history", True, None),
        ("sales_analysis", False, "ToolException"),
    ]
    assert last_reason(result, "takeover") == "sales_analysis_failed"
    assert result.takeover["degrade"] == "sales_analysis failed: ToolException"


def test_completed_analysis_does_not_run_the_degrade_step():
    result, _, invoker = run("B204", full_script("B204"))

    assert result.status == "completed"
    assert result.result["kind"] == "customer_report"
    assert {entry["phase"] for entry in result.tool_log} == {"agent"}
    assert invoker.calls == ["customer_history", "sales_analysis", "report_generation"]
    assert all(t["to"] != "degrade" for t in result.transitions)


def test_degrade_module_does_not_import_the_tool_implementations():
    tree = ast.parse(Path(degrade.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert not [name for name in imported if name == "src.tools" or name.startswith("src.tools.")]
