"""report_generation: fills fixed Markdown templates in Chinese.

Templates only format values from the request. No value is calculated here,
so every number in the output appears in the input (requirement 3.4). Templates
contain no numbers of their own.
"""

from src.tools.schemas import (
    CustomerAnalysisReportInput,
    FollowUpReportInput,
    QuoteReportInput,
    ReportGenerationOutput,
    ReportRequest,
)

TIER_LABEL = {"new": "新客户", "regular": "老客户", "vip": "VIP 客户"}
STOCK_LABEL = {"in_stock": "充足", "low_stock": "紧张", "out_of_stock": "缺货"}

FOLLOW_UP_TEMPLATES: dict[str, tuple[str, list[str]]] = {
    "missing_engine": (
        "发动机参数缺失",
        [
            "请问您的车辆具体是什么发动机型号？",
            "是原厂发动机还是改装过的？",
            "发动机排量和型号是什么，例如 2.3T EcoBoost 或 5.0L V8？",
        ],
    ),
    "low_confidence": (
        "适配置信度较低",
        [
            "您能提供更详细的车辆信息吗？",
            "这是原厂配置还是有过改装？",
            "您之前是否安装过类似零件？",
        ],
    ),
    "non_standard_mod": (
        "检测到非标改装",
        [
            "您的车辆做过哪些改装？",
            "发动机是否更换过？",
            "悬挂、刹车等系统是否改装过？",
        ],
    ),
    "bulk_purchase": (
        "批量采购",
        [
            "需要安装到多少辆车上？",
            "是否有安装时间要求？",
            "是否需要分批发货？",
        ],
    ),
}


def report_generation(request: ReportRequest) -> ReportGenerationOutput:
    if isinstance(request, CustomerAnalysisReportInput):
        return _customer_analysis(request)
    if isinstance(request, QuoteReportInput):
        return _quote(request)
    if isinstance(request, FollowUpReportInput):
        return _follow_up(request)
    raise TypeError(f"unsupported report request: {type(request).__name__}")


def _money(value: float) -> str:
    return f"${value:,.2f}"


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _customer_analysis(request: CustomerAnalysisReportInput) -> ReportGenerationOutput:
    a = request.analysis
    lines = [
        "# 客户分析报告",
        "",
        f"客户：{request.customer_name}（{request.customer_id}）",
        f"客户等级：{TIER_LABEL[request.loyalty_tier]}",
        "",
        "## 订单摘要",
        f"- 订单数：{a.order_count}（不含已取消订单 {a.cancelled_order_count} 笔）",
        f"- 累计金额：{_money(a.cumulative_amount)}",
    ]
    if a.average_order_amount is None:
        lines.append("- 平均订单金额：无有效订单")
        lines.append("- 平均单价：无有效订单")
    else:
        lines.append(f"- 平均订单金额：{_money(a.average_order_amount)}")
        if a.average_unit_price is None:
            lines.append("- 平均单价：无商品明细")
        else:
            lines.append(f"- 平均单价：{_money(a.average_unit_price)}")
    if a.first_order_date is not None and a.last_order_date is not None:
        lines.append(
            f"- 首单日期：{a.first_order_date.isoformat()}；最近一单日期：{a.last_order_date.isoformat()}"
        )

    lines += ["", "## 高频零件"]
    if a.top_parts:
        for part in a.top_parts:
            lines.append(
                f"- {part.part_number}：出现在 {part.order_count} 张订单中，"
                f"合计 {part.quantity} 件，金额 {_money(part.amount)}"
            )
    else:
        lines.append("- 无零件记录")

    lines += ["", "## 复购间隔"]
    if a.average_repurchase_interval_days is None:
        lines.append("- 有效订单不足两张，无法计算复购间隔")
    else:
        intervals = "、".join(str(days) for days in a.repurchase_intervals_days)
        lines.append(
            f"- 平均复购间隔：{a.average_repurchase_interval_days:.1f} 天（逐次间隔：{intervals} 天）"
        )

    lines += ["", "---", "数字由销售分析工具计算，本报告只负责排版。"]
    return ReportGenerationOutput(
        report_type="customer_analysis",
        title=f"客户分析报告 - {request.customer_name}",
        content="\n".join(lines),
    )


def _quote(request: QuoteReportInput) -> ReportGenerationOutput:
    lines = [
        "# 标准报价单",
        "",
        f"客户编号：{request.customer_id}",
        "",
        "## 零件明细",
        "| 零件编号 | 描述 | 数量 | 单价 | 小计 | 库存状态 |",
        "|---|---|---|---|---|---|",
    ]
    for line in request.lines:
        lines.append(
            f"| {line.part_number} | {line.description} | {line.quantity} | "
            f"{_money(line.unit_price)} | {_money(line.line_total)} | {STOCK_LABEL[line.stock_status]} |"
        )
    lines += [
        "",
        "## 报价摘要",
        f"- 原价合计：{_money(request.original_total)}",
        f"- 最终报价：{_money(request.final_total)}",
        f"- 总折扣率：{_percent(request.total_discount_rate)}",
        f"- 是否超过毛利红线：{'是' if request.exceeds_margin_redline else '否'}",
    ]
    if request.exceeds_margin_redline:
        lines += ["", "超过毛利红线的报价需经销售经理审批后才能发出。"]
    return ReportGenerationOutput(
        report_type="quote",
        title=f"标准报价单 - {request.customer_id}",
        content="\n".join(lines),
    )


def _follow_up(request: FollowUpReportInput) -> ReportGenerationOutput:
    description, questions = FOLLOW_UP_TEMPLATES[request.scenario]
    lines = [f"# 追问单 - {description}", "", "## 需要确认的问题"]
    lines += [f"- {question}" for question in questions]
    return ReportGenerationOutput(
        report_type="follow_up",
        title=f"追问单 - {description}",
        content="\n".join(lines),
    )
