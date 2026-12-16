"""In-process tool backend used by the agent runtime (tasks 4.5 and 4.6).

Validates: Requirements 3.1, 3.2, 5.2 (the backend has the same call signature as ToolBackend.call)
"""

import pytest

from src.datasource.mock import MockDataSource
from src.runtime.tool_invoker import IMPLEMENTATIONS, InProcessToolBackend, as_invoker
from src.runtime.tool_specs import TOOL_SPECS
from src.tools.schemas import ToolResult
from src.utils import config_manager

FAKE_KEY = "sk-tool-fake-key-0123456789"


class BrokenCustomerSource(MockDataSource):
    def get_customer(self, customer_id):
        raise ConnectionError("source down")


@pytest.fixture
def backend() -> InProcessToolBackend:
    return InProcessToolBackend(MockDataSource())


def test_backend_exposes_the_eight_tools_in_the_tool_specs():
    assert len(IMPLEMENTATIONS) == 8
    assert set(IMPLEMENTATIONS) == set(TOOL_SPECS)


def test_call_runs_the_real_tool(backend):
    result = backend.call("customer_history", {"customer_id": "B204"}, 10.0)

    assert result.ok is True
    assert result.tool_name == "customer_history"
    assert result.output["found"] is True
    assert result.output["customer_id"] == "B204"


def test_sales_analysis_excludes_cancelled_orders_for_b204(backend):
    result = backend.call("sales_analysis", {"customer_id": "B204"}, 10.0)

    # Non-cancelled orders in mock_data: 2043.47 + 1350.00
    assert result.output["cumulative_amount"] == pytest.approx(3393.47)


def test_unknown_tool_is_a_failure_result_not_an_exception(backend):
    result = backend.call("delete_everything", {}, 10.0)

    assert result.ok is False
    assert result.error_type == "ToolNotFound"


def test_missing_required_argument_is_a_validation_failure(backend):
    result = backend.call("fitment_lookup", {"make": "toyota"}, 10.0)

    assert result.ok is False
    assert result.error_type == "ValidationError"
    assert "model" in result.error_message


def test_extra_argument_is_rejected(backend):
    result = backend.call("customer_history", {"customer_id": "B204", "discount": 0.5}, 10.0)

    assert result.error_type == "ValidationError"


def test_data_source_failure_is_reported_as_a_failure_result():
    result = InProcessToolBackend(BrokenCustomerSource()).call("customer_history", {"customer_id": "B204"}, 10.0)

    assert result.ok is False
    assert result.error_type == "ConnectionError"
    assert result.error_message == "source down"


class KeyEchoingCustomerSource(MockDataSource):
    def get_customer(self, customer_id):
        raise ConnectionError(f"source rejected key {FAKE_KEY}")


def test_data_source_error_text_is_scrubbed_before_it_is_stored(monkeypatch):
    """The failure message is stored in the tool result, the trace and the state, so the configured key is removed (task 4.14)."""
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_KEY)
    monkeypatch.setattr(config_manager, "_config", None)

    result = InProcessToolBackend(KeyEchoingCustomerSource()).call("customer_history", {"customer_id": "B204"}, 10.0)

    assert result.ok is False
    assert FAKE_KEY not in result.error_message
    assert result.error_message == "source rejected key <redacted>"


def test_manual_search_needs_no_data_source(backend):
    result = backend.call("manual_search", {"query": "车身面板 定位 固定"}, 10.0)

    assert result.ok is True
    assert result.output["hits"]


def test_as_invoker_returns_tool_results(backend):
    invoke = as_invoker(backend, 10.0)

    result = invoke("customer_history", {"customer_id": "cust_001"})

    assert isinstance(result, ToolResult)
    assert result.output["customer_id"] == "cust_001"
