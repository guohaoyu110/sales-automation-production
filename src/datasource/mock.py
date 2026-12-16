"""MockDataSource: reads the phase-1 JSON files under mock_data.

Reload rule (task 7.4): the three JSON files are loaded when the object is created. Each read
method first calls stat() on the three files. A file whose st_mtime_ns differs from the value
recorded at its last successful load is parsed again. Unchanged files are not parsed again.

A changed file is parsed and turned into records before any loaded data is replaced. If the new
content is malformed, the read raises, the old records stay in place for the next attempt, and
the next read tries the file again. A missing or malformed file never produces silent results.

Limit: a rewrite that leaves the mtime unchanged is not detected. This can happen when a file is
replaced within the filesystem's timestamp resolution, or when its mtime is restored afterwards.
"""

import json
import threading
from pathlib import Path
from typing import Any

from src.datasource.models import (
    Customer,
    FitmentEntry,
    FitmentQuery,
    Modification,
    Order,
    OrderItem,
    Part,
    RecommendedAccessory,
)
from src.datasource.normalize import normalize_key

DEFAULT_MOCK_DATA_DIR = Path(__file__).resolve().parents[2] / "mock_data"

INVENTORY_FILE = "inventory_pricing.json"
FITMENT_FILE = "vehicle_fitment.json"
CUSTOMER_FILE = "customer_history.json"
DATA_FILES = (INVENTORY_FILE, FITMENT_FILE, CUSTOMER_FILE)

_NON_STANDARD_KEY = "known_non_standard_mods"


def _load_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


class MockDataSource:
    """DataSource backed by local JSON files. Reloads a file when its modification time changes."""

    def __init__(self, data_dir: Path | str = DEFAULT_MOCK_DATA_DIR) -> None:
        self._root = Path(data_dir)
        self._lock = threading.Lock()
        self._loaded_mtimes: dict[str, int] = {}
        self._parts: dict[str, Part] = {}
        self._fitment: list[FitmentEntry] = []
        self._modifications: list[Modification] = []
        self._customers: dict[str, Customer] = {}
        self._orders: dict[str, list[Order]] = {}
        self._refresh()

    def _refresh(self) -> None:
        """Reload every data file whose mtime changed since it was last loaded. Stats only when nothing changed."""
        with self._lock:
            # Stat before reading. If a file changes during the read, the stored mtime is older than the
            # content, so the next read reloads it again.
            mtimes = {name: (self._root / name).stat().st_mtime_ns for name in DATA_FILES}
            changed = [name for name in DATA_FILES if mtimes[name] != self._loaded_mtimes.get(name)]
            if not changed:
                return
            raw = {name: _load_json(self._root / name) for name in changed}
            # Build every replacement before assigning any of them, so one bad file changes nothing.
            updates: dict[str, Any] = {}
            if INVENTORY_FILE in raw:
                updates["_parts"] = _build_parts(raw[INVENTORY_FILE])
            if FITMENT_FILE in raw:
                updates["_fitment"] = _flatten_fitment(raw[FITMENT_FILE])
                updates["_modifications"] = _build_modifications(raw[FITMENT_FILE])
            if CUSTOMER_FILE in raw:
                updates["_customers"], updates["_orders"] = _build_customers(raw[CUSTOMER_FILE])
            for attribute, value in updates.items():
                setattr(self, attribute, value)
            self._loaded_mtimes.update({name: mtimes[name] for name in changed})

    def get_fitment(self, query: FitmentQuery) -> list[FitmentEntry]:
        self._refresh()
        make = normalize_key(query.make)
        model = normalize_key(query.model)
        part_type = normalize_key(query.part_type) if query.part_type else None
        return [
            entry
            for entry in self._fitment
            if entry.make == make
            and entry.model == model
            and (part_type is None or entry.part_type == part_type)
        ]

    def get_part(self, part_number: str) -> Part | None:
        self._refresh()
        return self._parts.get(part_number.strip())

    def list_parts(self) -> list[Part]:
        self._refresh()
        return list(self._parts.values())

    def get_customer(self, customer_id: str) -> Customer | None:
        self._refresh()
        return self._customers.get(customer_id.strip())

    def get_orders(self, customer_id: str) -> list[Order]:
        self._refresh()
        return list(self._orders.get(customer_id.strip(), []))

    def get_modifications(self, make: str, model: str) -> list[Modification]:
        self._refresh()
        wanted_make = normalize_key(make)
        wanted_model = normalize_key(model)
        return [
            record
            for record in self._modifications
            if record.make == wanted_make and record.model and record.model in wanted_model
        ]


def _build_parts(pricing: dict[str, Any]) -> dict[str, Part]:
    return {
        number: Part(
            part_number=number,
            description=raw.get("description", ""),
            base_price=raw["base_price"],
            inventory_level=raw["inventory_level"],
            low_stock_threshold=raw["low_stock_threshold"],
            lead_time_days=raw.get("lead_time_days"),
        )
        for number, raw in pricing["parts"].items()
    }


def _build_modifications(fitment: dict[str, Any]) -> list[Modification]:
    return [
        Modification(
            make=normalize_key(raw["make"]),
            model=normalize_key(raw["model"]),
            original_engine=raw["original_engine"],
            common_swaps=raw.get("common_swaps", []),
            notes=raw.get("notes", ""),
        )
        for raw in fitment.get(_NON_STANDARD_KEY, [])
    ]


def _build_customers(customers_file: dict[str, Any]) -> tuple[dict[str, Customer], dict[str, list[Order]]]:
    customers: dict[str, Customer] = {}
    orders: dict[str, list[Order]] = {}
    for customer_id, raw in customers_file["customers"].items():
        customers[customer_id] = Customer(
            customer_id=customer_id,
            name=raw["name"],
            loyalty_tier=raw["loyalty_tier"],
        )
        orders[customer_id] = [_to_order(customer_id, raw_order) for raw_order in raw.get("orders", [])]
    return customers, orders


def _flatten_fitment(fitment: dict[str, Any]) -> list[FitmentEntry]:
    """Turn the nested vehicle_fitment.json into one FitmentEntry per part and engine."""
    entries: list[FitmentEntry] = []
    for make, models in fitment.items():
        if make == _NON_STANDARD_KEY:
            continue
        for model, model_data in models.items():
            years = list(model_data.get("years", []))
            # Each group is (engine_code, compatible_parts). Engine variants come first,
            # then parts that apply to every engine (engine_code None).
            groups: list[tuple[str | None, dict[str, Any]]] = [
                (variant["engine_code"], variant["compatible_parts"])
                for variant in model_data.get("engine_variants", {}).values()
            ]
            if "compatible_parts" in model_data:
                groups.append((None, model_data["compatible_parts"]))
            for engine_code, parts in groups:
                for part_type, raw in parts.items():
                    entries.append(
                        FitmentEntry(
                            make=normalize_key(make),
                            model=normalize_key(model),
                            part_type=normalize_key(part_type),
                            part_number=raw["part_number"],
                            description=raw.get("description", ""),
                            confidence=raw["confidence"],
                            notes=raw.get("notes", ""),
                            years=years,
                            engine_code=engine_code,
                            installation_prerequisites=list(raw.get("installation_prerequisites", [])),
                            recommended_accessories=[
                                RecommendedAccessory(**accessory)
                                for accessory in raw.get("recommended_accessories", [])
                            ],
                        )
                    )
    return entries


def _to_order(customer_id: str, raw: dict[str, Any]) -> Order:
    return Order(
        order_id=raw["order_id"],
        customer_id=customer_id,
        order_date=raw["date"],
        status=raw["status"],
        total_amount=raw["total_amount"],
        shipping_status=raw["shipping_status"],
        carrier=raw.get("carrier"),
        tracking_number=raw.get("tracking_number"),
        estimated_delivery=raw.get("estimated_delivery"),
        actual_delivery=raw.get("actual_delivery"),
        items=[
            OrderItem(
                part_number=item["part_number"],
                quantity=item["quantity"],
                unit_price=item["unit_price"],
                total=item["total"],
            )
            for item in raw.get("items", [])
        ],
    )
