"""Customer ID detection (task 4.6): B204 format and cust_001 format.

Validates: Requirements 1.3, 6.5 (a customer analysis or repurchase must name the right customer)
"""

import pytest

from src.agent.inquiry_rules import extract_customer_id
from src.routing.features import extract_features


@pytest.mark.parametrize(
    "text, expected",
    [
        ("B204 上次的同样的零件", "B204"),
        ("请分析客户 cust_001 的采购情况", "cust_001"),
        ("cust_003", "cust_003"),
        ("cust_0010 的订单", None),   # four digits are not a customer ID
        ("xcust_001 的订单", None),   # a letter before the ID is not a boundary
        ("cust_001x", None),          # a letter after the ID is not a boundary
        ("没有客户编号", None),
    ],
)
def test_customer_id_formats(text, expected):
    assert extract_customer_id(text) == expected


def test_cust_001_repurchase_is_detected_by_the_routing_features():
    features = extract_features("cust_001 上次的同样的零件")

    assert features.customer_id == "cust_001"
    assert features.is_repurchase is True
    assert features.missing_fields == []
