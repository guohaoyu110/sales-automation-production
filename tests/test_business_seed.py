"""scripts/seed_mysql.py maps mock_data to rows without cleaning it, and stops on broken references.

Tested on SQLite. The same code runs against MySQL.
"""

import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select

from business_api.models import CustomerRow, OrderRow
from scripts.seed_mysql import SeedError, build_rows, check_references, seed
from src.datasource.mock import DEFAULT_MOCK_DATA_DIR


def _copy_mock_data(tmp_path: Path) -> Path:
    target = tmp_path / "mock_data"
    shutil.copytree(DEFAULT_MOCK_DATA_DIR, target)
    return target


def test_row_counts_match_mock_data():
    rows = build_rows(DEFAULT_MOCK_DATA_DIR)
    assert {name: len(items) for name, items in rows.items()} == {
        "parts": 15,
        "customers": 4,
        "orders": 7,
        "order_items": 10,
        "fitment": 8,
        "modifications": 1,
    }


def test_customer_order_count_matches_order_list():
    # order_count was recomputed from the order list in mock_data, so the seed copies values that agree.
    rows = build_rows(DEFAULT_MOCK_DATA_DIR)
    for customer in rows["customers"]:
        orders = [order for order in rows["orders"] if order["customer_id"] == customer["customer_id"]]
        assert customer["order_count"] == len(orders), customer["customer_id"]


def test_references_to_all_parts_resolve_in_mock_data():
    assert check_references(build_rows(DEFAULT_MOCK_DATA_DIR)) == []


def test_missing_part_stops_the_load(tmp_path):
    data_dir = _copy_mock_data(tmp_path)
    pricing_path = data_dir / "inventory_pricing.json"
    pricing = json.loads(pricing_path.read_text(encoding="utf-8"))
    del pricing["parts"]["BP-FJ40-78"]
    pricing_path.write_text(json.dumps(pricing, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(SeedError, match="BP-FJ40-78"):
        check_references(build_rows(data_dir))


def test_value_with_more_decimals_than_the_column_is_refused(tmp_path):
    data_dir = _copy_mock_data(tmp_path)
    pricing_path = data_dir / "inventory_pricing.json"
    pricing = json.loads(pricing_path.read_text(encoding="utf-8"))
    pricing["parts"]["BP-FJ40-78"]["base_price"] = 289.995
    pricing_path.write_text(json.dumps(pricing, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(SeedError, match="more than 2 decimal places"):
        build_rows(data_dir)


def test_seed_is_repeatable(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'seed.db'}")
    rows = build_rows(DEFAULT_MOCK_DATA_DIR)
    first = seed(engine, rows)
    second = seed(engine, rows)
    assert first == second == {
        "customers": 4,
        "modifications": 1,
        "parts": 15,
        "fitment": 8,
        "orders": 7,
        "order_items": 10,
    }
    with engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(OrderRow)).scalar_one() == 7
        assert connection.execute(select(func.count()).select_from(CustomerRow)).scalar_one() == 4
    engine.dispose()
