"""report_generation: templates that only print numbers from their input."""

from numeric_check import leaf_numbers, numbers_in_output, printed_numbers
from src.datasource import MockDataSource
from src.tools.inventory_pricing import inventory_pricing
from src.tools.report_generation import report_generation
from src.tools.sales_analysis import sales_analysis
from src.tools.schemas import (
    CustomerAnalysisReportInput,
    FollowUpReportInput,
    InventoryPricingInput,
    QuoteLine,
    QuoteReportInput,
    SalesAnalysisInput,
)


def test_customer_analysis_report_prints_only_numbers_from_the_analysis():
    source = MockDataSource()
    analysis = sales_analysis(source, SalesAnalysisInput(customer_id="cust_001"))
    request = CustomerAnalysisReportInput(
        report_type="customer_analysis",
        customer_id="cust_001",
        customer_name="John Smith",
        loyalty_tier="vip",
        analysis=analysis,
    )

    report = report_generation(request)

    assert report.report_type == "customer_analysis"
    assert "2,499.98" in report.content
    assert "97.0 天" in report.content
    allowed = numbers_in_output(leaf_numbers(analysis.model_dump()))
    allowed.update(str(n) for n in analysis.repurchase_intervals_days)
    assert printed_numbers(report.content) <= allowed


def test_quote_report_renders_lines_totals_and_redline_status():
    source = MockDataSource()
    lines = []
    prices = []
    for part_number, quantity in [("BP-FJ40-78", 12), ("SUS-FJ40-HD", 1)]:
        price = inventory_pricing(
            source, InventoryPricingInput(part_number=part_number, quantity=quantity, loyalty_tier="vip")
        )
        prices.append(price)
        lines.append(
            QuoteLine(
                part_number=part_number,
                description=price.description,
                quantity=quantity,
                unit_price=price.unit_price,
                line_total=price.final_price,
                stock_status=price.stock_status,
            )
        )
    original = sum(price.original_price for price in prices)
    final = sum(line.line_total for line in lines)
    request = QuoteReportInput(
        report_type="quote",
        customer_id="cust_001",
        lines=lines,
        original_total=original,
        final_total=final,
        total_discount_rate=1 - final / original,
        exceeds_margin_redline=True,
    )

    report = report_generation(request)

    assert "| BP-FJ40-78 |" in report.content
    assert "是否超过毛利红线：是" in report.content
    assert "需经销售经理审批" in report.content
    allowed = numbers_in_output(leaf_numbers(request.model_dump()))
    allowed.update(str(line.quantity) for line in lines)
    assert printed_numbers(report.content) <= allowed


def test_follow_up_report_lists_the_scenario_questions():
    report = report_generation(FollowUpReportInput(report_type="follow_up", scenario="missing_engine"))
    assert "发动机参数缺失" in report.title
    assert "请问您的车辆具体是什么发动机型号？" in report.content
