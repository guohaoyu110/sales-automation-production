"""customer_history and sales_analysis: known-order checks and checks on the mock data."""

import pytest

from src.datasource import MockDataSource
from src.tools.customer_history import customer_history
from src.tools.sales_analysis import sales_analysis
from src.tools.schemas import CustomerHistoryInput, SalesAnalysisInput


def test_sales_analysis_matches_hand_computed_known_orders(order_fixture_dir):
    """Expected values come from the fixture's order table in conftest.py, not from the code."""
    result = sales_analysis(MockDataSource(order_fixture_dir), SalesAnalysisInput(customer_id="C1"))

    assert result.found
    assert result.order_count == 2
    assert result.cancelled_order_count == 1
    assert result.cumulative_amount == pytest.approx(300.0)
    assert result.average_order_amount == pytest.approx(150.0)
    # item amounts 60 + 40 + 50 + 150 = 300 over quantities 2 + 1 + 1 + 5 = 9
    assert result.average_unit_price == pytest.approx(300.0 / 9)
    assert result.first_order_date.isoformat() == "2024-01-01"
    assert result.last_order_date.isoformat() == "2024-03-01"
    # 2024 is a leap year, so 1 Jan to 1 Mar is 31 + 29 = 60 days
    assert result.repurchase_intervals_days == [60]
    assert result.average_repurchase_interval_days == pytest.approx(60.0)
    # A is in 2 orders (quantity 3), C in 1 order (quantity 5), B in 1 order (quantity 1)
    assert [(p.part_number, p.order_count, p.quantity, p.amount) for p in result.top_parts] == [
        ("A", 2, 3, pytest.approx(110.0)),
        ("C", 1, 5, pytest.approx(150.0)),
        ("B", 1, 1, pytest.approx(40.0)),
    ]


def test_customer_history_counts_all_orders_and_lists_active_shipments(order_fixture_dir):
    result = customer_history(MockDataSource(order_fixture_dir), CustomerHistoryInput(customer_id="C1"))

    assert result.found
    assert result.order_count == 3
    assert result.total_order_amount == pytest.approx(800.0)
    assert result.latest_order.order_id == "O3"
    # O2 is cancelled, so its pending shipping does not count as active
    assert result.active_shipment_order_ids == ["O3"]


def test_sales_analysis_on_mock_customer_with_two_orders():
    result = sales_analysis(MockDataSource(), SalesAnalysisInput(customer_id="cust_001"))
    assert result.order_count == 2
    assert result.cumulative_amount == pytest.approx(2499.98)
    assert result.average_order_amount == pytest.approx(1249.99)
    # 2023-10-15 to 2024-01-20 is 97 days
    assert result.repurchase_intervals_days == [97]


def test_customer_history_reports_in_transit_order_for_mock_customer():
    result = customer_history(MockDataSource(), CustomerHistoryInput(customer_id="cust_002"))
    assert result.loyalty_tier == "regular"
    assert result.active_shipment_order_ids == ["ord_20240205_001"]


def test_unknown_customer_is_not_found_in_both_tools():
    source = MockDataSource()
    assert not sales_analysis(source, SalesAnalysisInput(customer_id="nobody")).found
    assert not customer_history(source, CustomerHistoryInput(customer_id="nobody")).found
