"""inventory_check through the shared tool backend (task 7.4).

A failed backend call (ok is false) marks the line item as "价格库中未找到该零件" and does not
fail the run. The failure is a real one: the data source reads a temporary copy of mock_data,
the copy is corrupted after the backend is built, and the next read raises.
"""

import os
import shutil
from pathlib import Path

import pytest

from src.agent.graph import PART_NOT_FOUND_TEXT, process_inquiry
from src.datasource import factory
from src.datasource.mock import DATA_FILES, DEFAULT_MOCK_DATA_DIR, MockDataSource
from src.runtime.tool_backend import close_shared_tool_backend, shared_tool_backend

INQUIRY = "Need 2 sets of steel body panels for a 1978 Toyota FJ40."


@pytest.fixture
def local_backend_env(monkeypatch):
    monkeypatch.setenv("TOOL_BACKEND", "local")
    monkeypatch.setenv("DATA_SOURCE", "mock")
    monkeypatch.setenv("MCP_SERVER_URL", "")
    close_shared_tool_backend()
    yield
    close_shared_tool_backend()


def test_failed_backend_call_marks_the_line_item_and_the_run_completes(
    tmp_path: Path, monkeypatch, no_llm_network, local_backend_env
):
    for name in DATA_FILES:
        shutil.copy(DEFAULT_MOCK_DATA_DIR / name, tmp_path / name)
    monkeypatch.setattr(factory, "MockDataSource", lambda: MockDataSource(tmp_path))

    backend = shared_tool_backend()
    assert type(backend).__name__ == "InProcessToolBackend"

    inventory = tmp_path / "inventory_pricing.json"
    inventory.write_text("{ truncated", encoding="utf-8")
    stat = inventory.stat()
    os.utime(inventory, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10 * 1_000_000_000))

    probe = backend.call(
        "inventory_pricing", {"part_number": "BP-FJ40-78", "quantity": 2, "loyalty_tier": "new"}, 10.0
    )
    assert probe.ok is False and probe.error_type == "JSONDecodeError"

    state = process_inquiry(INQUIRY)

    assert state["status"] == "completed"
    assert state["failure"] is None
    items = state["line_items"]
    assert items, "the inquiry should produce at least one line item"
    assert all(item["priced"] is False for item in items)
    assert all(item["description"] == PART_NOT_FOUND_TEXT for item in items)
    assert state["price_calculation"]["final_price"] == 0
