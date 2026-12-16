"""Load mock_data into the business tables used by the test business API.

This script maps fields and converts types. It does not clean data. Values are
copied as they appear in mock_data, including values that disagree with each
other (for example customer order_count). Two checks stop the load:

- every order_items.part_number and fitment.part_number must exist in parts;
- every money or decimal value must fit its column without rounding.

Each run replaces the rows of the six business tables and leaves other tables
alone. Usage (MYSQL_URL is read from .env or the environment):

    venv/bin/python scripts/seed_mysql.py
    venv/bin/python scripts/seed_mysql.py --data-dir mock_data
"""

import argparse
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func, insert, select  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

from business_api.db import make_engine  # noqa: E402
from business_api.models import Base  # noqa: E402

DEFAULT_DATA_DIR = ROOT / "mock_data"
_NON_STANDARD_KEY = "known_non_standard_mods"


class SeedError(RuntimeError):
    """The mock data cannot be loaded as it is."""


def _load(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _fixed(value: Any, scale: int, field: str) -> Decimal:
    """Convert a JSON number to Decimal and refuse values that need more decimal places than the column has."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SeedError(f"{field}: expected a number, got {value!r}")
    number = Decimal(str(value))
    if number.as_tuple().exponent < -scale:
        raise SeedError(f"{field}: {value!r} has more than {scale} decimal places")
    return number


def _day(value: str | None, field: str) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise SeedError(f"{field}: {value!r} is not an ISO date") from exc


def _field(raw: dict[str, Any], key: str, where: str) -> Any:
    if key not in raw:
        raise SeedError(f"{where}: missing field {key!r}")
    return raw[key]


def _parts_rows(pricing: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for number, raw in pricing["parts"].items():
        where = f"parts[{number}]"
        rows.append(
            {
                "part_number": number,
                "description": _field(raw, "description", where),
                "base_price": _fixed(_field(raw, "base_price", where), 2, f"{where}.base_price"),
                "quantity_threshold": raw.get("quantity_threshold"),
                "percentage_discount": (
                    _fixed(raw["percentage_discount"], 4, f"{where}.percentage_discount")
                    if raw.get("percentage_discount") is not None
                    else None
                ),
                "inventory_level": _field(raw, "inventory_level", where),
                "low_stock_threshold": _field(raw, "low_stock_threshold", where),
                "lead_time_days": raw.get("lead_time_days"),
            }
        )
    return rows


def _customer_rows(customers: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for customer_id, raw in customers["customers"].items():
        where = f"customers[{customer_id}]"
        rows.append(
            {
                "customer_id": customer_id,
                "name": _field(raw, "name", where),
                "loyalty_tier": _field(raw, "loyalty_tier", where),
                "join_date": _day(raw.get("join_date"), f"{where}.join_date"),
                "total_spent": (
                    _fixed(raw["total_spent"], 2, f"{where}.total_spent") if raw.get("total_spent") is not None else None
                ),
                "order_count": raw.get("order_count"),
                "email": raw.get("email"),
                "phone": raw.get("phone"),
            }
        )
    return rows


def _order_rows(customers: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    orders: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    for customer_id, customer in customers["customers"].items():
        for raw in customer.get("orders", []):
            order_id = _field(raw, "order_id", f"orders of {customer_id}")
            where = f"orders[{order_id}]"
            orders.append(
                {
                    "order_id": order_id,
                    "customer_id": customer_id,
                    # Keyed by the column name "date" (design.md), not the ORM attribute order_date.
                    "date": _day(_field(raw, "date", where), f"{where}.date"),
                    "status": _field(raw, "status", where),
                    "total_amount": _fixed(_field(raw, "total_amount", where), 2, f"{where}.total_amount"),
                    "carrier": raw.get("carrier"),
                    "tracking_number": raw.get("tracking_number"),
                    "shipping_status": _field(raw, "shipping_status", where),
                    "estimated_delivery": _day(raw.get("estimated_delivery"), f"{where}.estimated_delivery"),
                    "actual_delivery": _day(raw.get("actual_delivery"), f"{where}.actual_delivery"),
                }
            )
            for index, item in enumerate(raw.get("items", [])):
                item_where = f"{where}.items[{index}]"
                items.append(
                    {
                        "order_id": order_id,
                        "part_number": _field(item, "part_number", item_where),
                        "quantity": _field(item, "quantity", item_where),
                        "unit_price": _fixed(_field(item, "unit_price", item_where), 2, f"{item_where}.unit_price"),
                        "total": _fixed(_field(item, "total", item_where), 2, f"{item_where}.total"),
                    }
                )
    return orders, items


def _fitment_rows(fitment: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for make, models in fitment.items():
        if make == _NON_STANDARD_KEY:
            continue
        for model, model_data in models.items():
            years = list(model_data.get("years", []))
            # Same grouping as MockDataSource: engine variants first, then parts that apply to every engine.
            groups: list[tuple[str | None, dict[str, Any]]] = [
                (variant["engine_code"], variant["compatible_parts"])
                for variant in model_data.get("engine_variants", {}).values()
            ]
            if "compatible_parts" in model_data:
                groups.append((None, model_data["compatible_parts"]))
            for engine_code, parts in groups:
                for part_type, raw in parts.items():
                    where = f"fitment[{make}][{model}][{part_type}]"
                    rows.append(
                        {
                            "make": make,
                            "model": model,
                            "years": years,
                            "engine_code": engine_code,
                            "part_type": part_type,
                            "part_number": _field(raw, "part_number", where),
                            "description": _field(raw, "description", where),
                            "confidence": _fixed(_field(raw, "confidence", where), 2, f"{where}.confidence"),
                            "notes": _field(raw, "notes", where),
                            "installation_prerequisites": list(raw.get("installation_prerequisites", [])),
                            "recommended_accessories": list(raw.get("recommended_accessories", [])),
                        }
                    )
    return rows


def _modification_rows(fitment: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for index, raw in enumerate(fitment.get(_NON_STANDARD_KEY, [])):
        where = f"{_NON_STANDARD_KEY}[{index}]"
        rows.append(
            {
                "make": _field(raw, "make", where),
                "model": _field(raw, "model", where),
                "original_engine": _field(raw, "original_engine", where),
                "common_swaps": list(raw.get("common_swaps", [])),
                "notes": _field(raw, "notes", where),
            }
        )
    return rows


def build_rows(data_dir: Path = DEFAULT_DATA_DIR) -> dict[str, list[dict[str, Any]]]:
    """Map the mock_data JSON files to rows, keyed by table name. Raises SeedError on a missing field or bad number."""
    pricing = _load(data_dir / "inventory_pricing.json")
    fitment = _load(data_dir / "vehicle_fitment.json")
    customers = _load(data_dir / "customer_history.json")
    orders, items = _order_rows(customers)
    return {
        "parts": _parts_rows(pricing),
        "customers": _customer_rows(customers),
        "orders": orders,
        "order_items": items,
        "fitment": _fitment_rows(fitment),
        "modifications": _modification_rows(fitment),
    }


def check_references(rows: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Raise SeedError when a foreign key has no target. Return warnings for references that are not foreign keys."""
    part_numbers = {row["part_number"] for row in rows["parts"]}
    customer_ids = {row["customer_id"] for row in rows["customers"]}
    order_ids = [row["order_id"] for row in rows["orders"]]

    for name, values in (("parts", [row["part_number"] for row in rows["parts"]]), ("orders", order_ids)):
        duplicates = sorted({value for value in values if values.count(value) > 1})
        if duplicates:
            raise SeedError(f"duplicate keys in {name}: {duplicates}")

    missing_parts = sorted(
        {row["part_number"] for row in rows["order_items"] if row["part_number"] not in part_numbers}
        | {row["part_number"] for row in rows["fitment"] if row["part_number"] not in part_numbers}
    )
    if missing_parts:
        raise SeedError(f"part numbers referenced by order_items or fitment are not in parts: {missing_parts}")

    missing_customers = sorted({row["customer_id"] for row in rows["orders"] if row["customer_id"] not in customer_ids})
    if missing_customers:
        raise SeedError(f"orders reference unknown customers: {missing_customers}")

    order_id_set = set(order_ids)
    missing_orders = sorted({row["order_id"] for row in rows["order_items"] if row["order_id"] not in order_id_set})
    if missing_orders:
        raise SeedError(f"order items reference unknown orders: {missing_orders}")

    # Accessory part numbers are stored as JSON and are not foreign keys, so a missing one is a warning.
    accessory_parts = {
        accessory["part_number"]
        for row in rows["fitment"]
        for accessory in row["recommended_accessories"]
    }
    return [
        f"recommended accessory {number} is not in parts"
        for number in sorted(accessory_parts - part_numbers)
    ]


def seed(engine: Engine, rows: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    """Create the business tables if needed, replace their rows in one transaction, and return row counts."""
    Base.metadata.create_all(engine)
    tables = {table.name: table for table in Base.metadata.sorted_tables}
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
        for name, table in tables.items():
            if rows[name]:
                connection.execute(insert(table), rows[name])
        return {
            name: connection.execute(select(func.count()).select_from(table)).scalar_one()
            for name, table in tables.items()
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="directory with the mock_data JSON files")
    args = parser.parse_args(argv)

    try:
        rows = build_rows(args.data_dir)
        warnings = check_references(rows)
        counts = seed(make_engine(), rows)
    except (SeedError, FileNotFoundError, json.JSONDecodeError, RuntimeError) as exc:
        print(f"seed failed: {exc}", file=sys.stderr)
        return 1
    except SQLAlchemyError as exc:
        # The driver message does not contain MYSQL_URL. Print only the exception class to be safe.
        print(f"seed failed: database error ({type(exc).__name__})", file=sys.stderr)
        return 1

    for warning in warnings:
        print(f"warning: {warning}")
    for name, count in counts.items():
        print(f"{name}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
