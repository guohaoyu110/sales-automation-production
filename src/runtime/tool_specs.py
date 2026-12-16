"""Tool descriptions and argument validation for the agent (decision D5).

Descriptions come from each tool's Pydantic input model, so the schema the model sees
is the same one the arguments are checked against. This module does not execute tools.
"""

from typing import Any

from pydantic import TypeAdapter, ValidationError

from src.tools.schemas import (
    CustomerHistoryInput,
    FitmentLookupInput,
    InstallRulesInput,
    InventoryPricingInput,
    ManualSearchInput,
    ModificationLookupInput,
    ReportRequestAdapter,
    SalesAnalysisInput,
)

# name -> (input adapter, description shown to the model)
TOOL_SPECS: dict[str, tuple[TypeAdapter, str]] = {
    "fitment_lookup": (
        TypeAdapter(FitmentLookupInput),
        "查询车型、年份与发动机对应的零件适配，返回零件编号、置信度和发动机是否匹配。只读。",
    ),
    "install_rules_lookup": (
        TypeAdapter(InstallRulesInput),
        "查询某车型某类零件的安装前置条件和推荐配件。只读。",
    ),
    "modification_lookup": (
        TypeAdapter(ModificationLookupInput),
        "查询某车型已知的改装记录和常见换装方案。只读。",
    ),
    "manual_search": (
        TypeAdapter(ManualSearchInput),
        "检索安装手册（合成内容），返回文档名、章节和相关片段。",
    ),
    "inventory_pricing": (
        TypeAdapter(InventoryPricingInput),
        "查询零件库存和阶梯价格。价格只能由本工具计算。",
    ),
    "customer_history": (
        TypeAdapter(CustomerHistoryInput),
        "查询客户等级、订单数、累计金额和最近一单的物流状态。",
    ),
    "sales_analysis": (
        TypeAdapter(SalesAnalysisInput),
        "基于订单数据计算客户采购指标：订单数、累计金额、平均单价、高频零件、复购间隔。确定性计算。",
    ),
    "report_generation": (
        ReportRequestAdapter,
        "按报告类型（customer_analysis、quote、follow_up）套用模板生成报告。报告中的数字只能来自输入。",
    ),
}


def openai_tool(name: str) -> dict[str, Any]:
    """OpenAI tools format for one tool, built from its input model's JSON Schema."""
    adapter, description = TOOL_SPECS[name]
    parameters = adapter.json_schema()
    parameters.pop("title", None)
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }


def tools_for(names: tuple[str, ...]) -> list[dict[str, Any]]:
    return [openai_tool(name) for name in names]


def validate_arguments(name: str, raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Check raw arguments against the tool's input model.

    Returns (normalized arguments, None) on success, or (None, error summary) on failure.
    The error summary names the fields and reasons only. It does not repeat the values.
    """
    adapter, _ = TOOL_SPECS[name]
    try:
        validated = adapter.validate_python(raw)
    except ValidationError as exc:
        details = [
            f"{'.'.join(str(part) for part in error['loc']) or 'arguments'}: {error['msg']}"
            for error in exc.errors()[:5]
        ]
        return None, "; ".join(details)
    return validated.model_dump(mode="json"), None
