"""MockDataSource reloads a JSON file when its modification time changes (task 7.4).

Each test copies the mock_data files into a temporary directory and edits the copy. The real
mock_data files are never written.
"""

import json
import os
import shutil
from pathlib import Path

import pytest

from src.datasource import mock as mock_module
from src.datasource.mock import MockDataSource
from src.datasource.models import FitmentQuery

MOCK_DIR = Path(mock_module.DEFAULT_MOCK_DATA_DIR)


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    for name in mock_module.DATA_FILES:
        shutil.copy(MOCK_DIR / name, tmp_path / name)
    return tmp_path


def _rewrite_json(path: Path, change) -> None:
    """Apply `change` to the parsed JSON, write it back, and move the mtime forward by 10 seconds.

    The explicit mtime change keeps the test independent of the filesystem's timestamp resolution.
    """
    payload = json.loads(path.read_text(encoding="utf-8"))
    change(payload)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    _move_mtime_forward(path)


def _move_mtime_forward(path: Path) -> None:
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10 * 1_000_000_000))


def _set_base_price(payload: dict) -> None:
    payload["parts"]["BP-FJ40-78"]["base_price"] = 300.0


def _set_body_panel_confidence(payload: dict) -> None:
    payload["toyota"]["fj40"]["compatible_parts"]["body_panels"]["confidence"] = 0.5


def _rename_customer(payload: dict) -> None:
    payload["customers"]["cust_001"]["name"] = "Renamed Customer"


def test_changed_inventory_file_is_read_again_on_the_next_call(data_dir):
    source = MockDataSource(data_dir)
    assert source.get_part("BP-FJ40-78").base_price == 289.99

    _rewrite_json(data_dir / "inventory_pricing.json", _set_base_price)

    assert source.get_part("BP-FJ40-78").base_price == 300.0


def test_changed_fitment_file_is_read_again_on_the_next_call(data_dir):
    query = FitmentQuery(make="toyota", model="fj40", part_type="body_panels")
    source = MockDataSource(data_dir)
    assert source.get_fitment(query)[0].confidence == 0.95

    _rewrite_json(data_dir / "vehicle_fitment.json", _set_body_panel_confidence)

    assert source.get_fitment(query)[0].confidence == 0.5


def test_changed_customer_file_is_read_again_on_the_next_call(data_dir):
    source = MockDataSource(data_dir)
    assert source.get_customer("cust_001").name == "John Smith"

    _rewrite_json(data_dir / "customer_history.json", _rename_customer)

    assert source.get_customer("cust_001").name == "Renamed Customer"


def test_unchanged_files_are_not_parsed_again(data_dir, monkeypatch):
    parsed: list[str] = []
    real_load = mock_module._load_json

    def counting_load(path: Path):
        parsed.append(path.name)
        return real_load(path)

    monkeypatch.setattr(mock_module, "_load_json", counting_load)
    source = MockDataSource(data_dir)
    assert sorted(parsed) == sorted(mock_module.DATA_FILES)

    parsed.clear()
    for _ in range(5):
        source.get_part("BP-FJ40-78")
        source.get_customer("cust_001")
        source.get_fitment(FitmentQuery(make="toyota", model="fj40"))
    assert parsed == []

    _rewrite_json(data_dir / "inventory_pricing.json", _set_base_price)
    source.get_part("BP-FJ40-78")
    assert parsed == ["inventory_pricing.json"], "only the changed file is parsed again"


def test_malformed_file_raises_and_the_next_good_version_is_loaded(data_dir):
    source = MockDataSource(data_dir)
    inventory = data_dir / "inventory_pricing.json"
    good_payload = json.loads(inventory.read_text(encoding="utf-8"))

    inventory.write_text("{ not valid json", encoding="utf-8")
    _move_mtime_forward(inventory)
    with pytest.raises(json.JSONDecodeError):
        source.get_part("BP-FJ40-78")

    _set_base_price(good_payload)
    inventory.write_text(json.dumps(good_payload, ensure_ascii=False), encoding="utf-8")
    _move_mtime_forward(inventory)
    assert source.get_part("BP-FJ40-78").base_price == 300.0
