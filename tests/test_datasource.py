"""MockDataSource reads mock_data JSON into records with the matching rules described in the protocol."""

from datetime import date

import pytest

from src.datasource import DataSource, MockDataSource
from src.datasource.models import FitmentQuery
from src.datasource.normalize import normalize_engine, normalize_key


def test_mock_source_satisfies_the_protocol():
    assert isinstance(MockDataSource(), DataSource)


def test_part_lookup_returns_price_and_stock():
    source = MockDataSource()
    part = source.get_part("BP-FJ40-78")
    assert part is not None
    assert (part.base_price, part.inventory_level, part.lead_time_days) == (289.99, 25, 7)
    assert source.get_part("NO-SUCH-PART") is None


def test_fitment_query_normalizes_names_and_filters_part_type():
    source = MockDataSource()
    entries = source.get_fitment(FitmentQuery(make="Toyota", model="FJ40", part_type="Body Panels"))
    assert [entry.part_number for entry in entries] == ["BP-FJ40-78"]

    mustang = source.get_fitment(FitmentQuery(make="ford", model="mustang", part_type="exhaust"))
    assert sorted(entry.engine_code for entry in mustang) == ["2.3T EcoBoost", "5.0L V8"]


def test_orders_are_parsed_with_dates_and_items():
    source = MockDataSource()
    orders = source.get_orders("cust_001")
    assert [order.order_id for order in orders] == ["ord_20240120_001", "ord_20231015_002"]
    assert orders[0].order_date == date(2024, 1, 20)
    assert sum(item.quantity for item in orders[0].items) == 3
    assert source.get_orders("no-such-customer") == []


def test_modification_lookup_matches_record_model_inside_query_model():
    source = MockDataSource()
    assert [m.model for m in source.get_modifications("toyota", "land_cruiser_fj60")] == ["fj60"]
    assert source.get_modifications("toyota", "fj40") == []


def test_missing_data_file_fails_loudly(tmp_path):
    with pytest.raises(FileNotFoundError):
        MockDataSource(tmp_path)


def test_normalize_helpers():
    assert normalize_key(" Body Panels ") == "body_panels"
    assert normalize_key("land-cruiser fj60") == "land_cruiser_fj60"
    assert normalize_engine("5.0L_V8") == normalize_engine("5.0L V8") == "5.0l v8"
