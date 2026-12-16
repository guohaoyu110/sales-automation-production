"""Contract tests (Property 10, requirement 4.3): the same assertions hold on MockDataSource and on HttpDataSource.

- MockDataSource reads mock_data.
- http_local: HttpDataSource calls the business API served over localhost, on the seeded SQLite database.
- http_live: HttpDataSource calls the running business API at BUSINESS_API_URL, backed by MySQL.
  Skipped unless BUSINESS_API_URL is set and the server answers /health.
"""

import os
from collections.abc import Iterator
from datetime import date

import httpx
import pytest

from src.datasource import DataSource, HttpDataSource, MockDataSource
from src.datasource.models import Customer, FitmentQuery

CUSTOMER_IDS = ["B204", "cust_001", "cust_002", "cust_003"]
FITMENT_QUERIES = [
    FitmentQuery(make="toyota", model="fj40"),
    FitmentQuery(make="ford", model="mustang"),
    FitmentQuery(make="jeep", model="wrangler_yj"),
    FitmentQuery(make="chevy", model="k10"),
]
MODIFICATION_QUERIES = [("toyota", "land_cruiser_fj60"), ("toyota", "fj40")]


@pytest.fixture(
    params=[
        "http_local",
        pytest.param(
            "http_live",
            marks=pytest.mark.skipif(not os.getenv("BUSINESS_API_URL"), reason="BUSINESS_API_URL is not set"),
        ),
    ]
)
def http_source(request) -> Iterator[HttpDataSource]:
    if request.param == "http_local":
        source = HttpDataSource(request.getfixturevalue("business_api_url"))
    else:
        url = os.environ["BUSINESS_API_URL"]
        try:
            with httpx.Client(trust_env=False, timeout=5.0) as probe:
                health = probe.get(f"{url.rstrip('/')}/health")
        except httpx.HTTPError:
            pytest.skip("business API at BUSINESS_API_URL is not reachable")
        if health.status_code != 200:
            pytest.skip(f"business API health check returned {health.status_code}")
        source = HttpDataSource(url)
    with source:
        yield source


def assert_contract(source: DataSource) -> None:
    """The assertions every data source must satisfy. The same function runs for each source."""
    part = source.get_part("BP-FJ40-78")
    assert part is not None
    assert (part.description, part.base_price, part.inventory_level, part.low_stock_threshold, part.lead_time_days) == (
        "钢制车身面板，Toyota FJ40 专用",
        289.99,
        25,
        5,
        7,
    )
    assert source.get_part("  BP-FJ40-78 ") == part
    assert source.get_part("NO-SUCH-PART") is None
    assert source.get_part("") is None

    parts = source.list_parts()
    assert len(parts) == 15
    assert {"INSTALL-KIT-FJ40", "SUS-K10-4INCH", "EX-MUSTANG-50"} <= {item.part_number for item in parts}

    body_panels = source.get_fitment(FitmentQuery(make="Toyota", model="FJ40", part_type="Body Panels"))
    assert [entry.part_number for entry in body_panels] == ["BP-FJ40-78"]

    mustang = source.get_fitment(FitmentQuery(make="ford", model="mustang", part_type="exhaust"))
    assert sorted(entry.engine_code for entry in mustang) == ["2.3T EcoBoost", "5.0L V8"]
    assert source.get_fitment(FitmentQuery(make="ford", model="ranger")) == []

    wrangler = {entry.part_type: entry for entry in source.get_fitment(FitmentQuery(make="jeep", model="wrangler yj"))}
    assert set(wrangler) == {"suspension", "brake"}
    assert wrangler["suspension"].engine_code is None
    assert [(a.part_number, a.required) for a in wrangler["suspension"].recommended_accessories] == [
        ("BL-EXT-YJ-4IN", True),
        ("DS-CV-YJ-4IN", True),
        ("CA-EXT-YJ", False),
    ]

    orders = source.get_orders("cust_001")
    assert sorted(order.order_id for order in orders) == ["ord_20231015_002", "ord_20240120_001"]
    first = next(order for order in orders if order.order_id == "ord_20240120_001")
    assert first.order_date == date(2024, 1, 20)
    assert first.total_amount == 1599.99
    assert [(i.part_number, i.quantity, i.unit_price, i.total) for i in first.items] == [
        ("SUS-FJ40-HD", 1, 1299.99, 1299.99),
        ("BP-FJ40-78", 1, 289.99, 289.99),
        ("INSTALL-KIT-FJ40", 1, 10.01, 10.01),
    ]
    assert source.get_orders("no-such-customer") == []

    assert source.get_customer("B204") == Customer(customer_id="B204", name="Apex Off-Road", loyalty_tier="regular")
    assert source.get_customer("no-such-customer") is None

    assert [m.model for m in source.get_modifications("toyota", "land_cruiser_fj60")] == ["fj60"]
    assert source.get_modifications("toyota", "fj40") == []


def test_mock_source_satisfies_the_contract():
    assert_contract(MockDataSource())


def test_http_source_satisfies_the_same_contract(http_source):
    assert_contract(http_source)


def test_http_source_returns_the_same_records_as_mock(http_source):
    mock = MockDataSource()

    assert sorted(http_source.list_parts(), key=lambda p: p.part_number) == sorted(
        mock.list_parts(), key=lambda p: p.part_number
    )
    for part in mock.list_parts():
        assert http_source.get_part(part.part_number) == part

    for customer_id in CUSTOMER_IDS:
        assert http_source.get_customer(customer_id) == mock.get_customer(customer_id)
        # Order of orders is not part of the contract: the mock keeps JSON order, the API sorts newest first.
        http_orders = sorted(http_source.get_orders(customer_id), key=lambda o: o.order_id)
        mock_orders = sorted(mock.get_orders(customer_id), key=lambda o: o.order_id)
        assert http_orders == mock_orders

    for query in FITMENT_QUERIES:
        assert http_source.get_fitment(query) == mock.get_fitment(query)
        for part_type in ("suspension", "brake", "exhaust", "body_panels"):
            typed = FitmentQuery(make=query.make, model=query.model, part_type=part_type)
            assert http_source.get_fitment(typed) == mock.get_fitment(typed)

    for make, model in MODIFICATION_QUERIES:
        assert http_source.get_modifications(make, model) == mock.get_modifications(make, model)
