"""Deterministic fallback results for a failed agent run (Requirements 6.2, 6.3).

- nonstandard_review -> technician_work_order: a technician work order marked "需人工复核". It lists
  only the material the tools returned before the failure. Nothing is priced or recommended here.
- analysis_report -> customer_report_degraded: a customer report with only the metrics from
  sales_analysis. The degrade step in Agent_Subgraph calls customer_history, sales_analysis and
  report_generation itself, through the run's tool backend (the same invoker the agent uses).
  customer_report_degraded decides the order of the calls and builds the report from their outputs.
  If a call fails, or the customer is not found, it returns no result and the run goes to takeover.

This module does not call a model and does not import the tool implementations (src/tools).
"""

from dataclasses import dataclass
from typing import Any, Callable, Protocol

NEEDS_REVIEW_NOTE = "需人工复核"
ANALYSIS_DEGRADE_NOTE = "降级说明：Agent 未能完成分析，本报告只包含销售分析工具计算的确定性指标。"


class ToolOutcome(Protocol):
    """The fields of a ToolResult that the degrade templates read."""

    tool_name: str
    ok: bool
    output: dict[str, Any] | None
    error_type: str | None


ToolCall = Callable[[str, dict[str, Any]], ToolOutcome]


@dataclass(frozen=True)
class DegradeContext:
    task_type: str
    inquiry_text: str
    vehicle_text: str
    tool_results: tuple[ToolOutcome, ...]
    failure: str


@dataclass(frozen=True)
class CustomerReportOutcome:
    """A customer report, or the reason there is none. `reason` is a short trace identifier."""

    result: dict[str, Any] | None
    reason: str = ""
    detail: str = ""


def technician_work_order(ctx: DegradeContext) -> dict[str, Any]:
    lines = [
        "# 技师工单（Agent 降级）",
        "",
        f"询盘：{ctx.inquiry_text}",
        f"车辆：{ctx.vehicle_text}",
        "",
        f"**{NEEDS_REVIEW_NOTE}**：Agent 辅助分析未能完成（{ctx.failure}）。下列资料未经确认，"
        "请技师依据适配表和安装手册人工确认后，再决定是否报价。",
        "",
        "## 已返回的资料",
    ]
    material = _material_lines(ctx.tool_results)
    lines += material if material else ["- 没有可用资料"]
    return {
        "kind": "technician_work_order",
        "title": "技师工单（需人工复核）",
        "content": "\n".join(lines),
        "needs_manual_review": True,
    }


def _material_lines(tool_results: tuple[ToolOutcome, ...]) -> list[str]:
    lines: list[str] = []
    for result in tool_results:
        if not result.ok or result.output is None:
            continue
        output = result.output
        if result.tool_name == "fitment_lookup" and output.get("found"):
            lines.append(
                f"- 适配：{output.get('part_number')}，置信度 {output.get('confidence')}，"
                f"发动机匹配 {output.get('engine_match')}"
            )
        elif result.tool_name == "install_rules_lookup" and output.get("found"):
            prerequisites = "；".join(output.get("installation_prerequisites", [])) or "无"
            lines.append(f"- 安装前置条件：{prerequisites}")
        elif result.tool_name == "modification_lookup" and output.get("found"):
            for record in output.get("records", []):
                swaps = "、".join(record.get("common_swaps", [])) or "无"
                lines.append(f"- 已知改装：{record.get('model')}（原厂 {record.get('original_engine')}），常见换装 {swaps}")
        elif result.tool_name == "manual_search":
            for hit in output.get("hits", []):
                lines.append(f"- 手册：{hit.get('document')} / {hit.get('section')}")
    return lines


def customer_report_degraded(customer_id: str | None, call: ToolCall) -> CustomerReportOutcome:
    """Customer analysis fallback (Requirement 6.2). Makes the deterministic calls in order, through `call`.

    1. customer_history: must succeed and find the customer.
    2. sales_analysis: must succeed and find the customer's orders.
    3. report_generation with report_type customer_analysis, using only the two outputs above.

    Every number in the report comes from the sales_analysis output. A failed call or a missing
    customer returns no result, and the caller sends the run to takeover.
    """
    if not customer_id:
        return CustomerReportOutcome(None, "customer_id_missing", "the run has no customer id")

    customer = call("customer_history", {"customer_id": customer_id})
    if not customer.ok:
        return CustomerReportOutcome(None, "customer_history_failed",
                                     f"customer_history failed: {customer.error_type}")
    if not (customer.output or {}).get("found"):
        return CustomerReportOutcome(None, "customer_not_found", f"customer_history: {customer_id} not found")

    analysis = call("sales_analysis", {"customer_id": customer_id})
    if not analysis.ok:
        return CustomerReportOutcome(None, "sales_analysis_failed",
                                     f"sales_analysis failed: {analysis.error_type}")
    if not (analysis.output or {}).get("found"):
        return CustomerReportOutcome(None, "sales_analysis_not_found",
                                     f"sales_analysis: no order data for {customer_id}")

    report = call("report_generation", {
        "report_type": "customer_analysis",
        "customer_id": customer_id,
        "customer_name": customer.output.get("name"),
        "loyalty_tier": customer.output.get("loyalty_tier"),
        "analysis": analysis.output,
    })
    if not report.ok:
        return CustomerReportOutcome(None, "report_generation_failed",
                                     f"report_generation failed: {report.error_type}")

    return CustomerReportOutcome(result={
        "kind": "customer_report_degraded",
        "title": report.output["title"],
        "content": f"{report.output['content']}\n\n{ANALYSIS_DEGRADE_NOTE}",
        "report_type": report.output["report_type"],
        "degraded": True,
    })


# Context-based templates. The analysis fallback is not one of them: it needs tool calls, so the
# subgraph runs customer_report_degraded itself.
DEGRADE_TEMPLATES = {
    "nonstandard_review": technician_work_order,
}


def apply_degrade(ctx: DegradeContext) -> dict[str, Any] | None:
    template = DEGRADE_TEMPLATES.get(ctx.task_type)
    return template(ctx) if template else None
