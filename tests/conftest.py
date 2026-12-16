import json
from pathlib import Path

import pytest


def _order(order_id, order_date, status, total, shipping, items):
    return {
        "order_id": order_id,
        "date": order_date,
        "status": status,
        "total_amount": total,
        "shipping_status": shipping,
        "items": items,
    }


@pytest.fixture
def order_fixture_dir(tmp_path: Path) -> Path:
    """A data directory with one customer whose order totals are computed by hand.

    C1 orders (non-cancelled unless noted):
      O1 2024-01-01 total 100.00: A x2 @30 (60.00), B x1 @40 (40.00)
      O2 2024-01-31 CANCELLED total 500.00: C x1 @500 (500.00)
      O3 2024-03-01 total 200.00: A x1 @50 (50.00), C x5 @30 (150.00)
    """
    customer_orders = [
        _order(
            "O1", "2024-01-01", "delivered", 100.0, "delivered",
            [
                {"part_number": "A", "quantity": 2, "unit_price": 30.0, "total": 60.0},
                {"part_number": "B", "quantity": 1, "unit_price": 40.0, "total": 40.0},
            ],
        ),
        _order(
            "O2", "2024-01-31", "cancelled", 500.0, "pending",
            [{"part_number": "C", "quantity": 1, "unit_price": 500.0, "total": 500.0}],
        ),
        _order(
            "O3", "2024-03-01", "shipped", 200.0, "in_transit",
            [
                {"part_number": "A", "quantity": 1, "unit_price": 50.0, "total": 50.0},
                {"part_number": "C", "quantity": 5, "unit_price": 30.0, "total": 150.0},
            ],
        ),
    ]
    files = {
        "inventory_pricing.json": {
            "parts": {},
            "loyalty_tiers": {"new": 1.0, "regular": 0.95, "vip": 0.90},
            "margin_redline": 0.15,
            "default_lead_time": 14,
        },
        "vehicle_fitment.json": {},
        "customer_history.json": {
            "customers": {
                "C1": {"customer_id": "C1", "name": "Known Order Co", "loyalty_tier": "regular", "orders": customer_orders}
            }
        },
    }
    for name, payload in files.items():
        (tmp_path / name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return tmp_path


@pytest.fixture(scope="session")
def seeded_business_engine(tmp_path_factory):
    """SQLite engine holding the business tables, seeded from mock_data by the same code that seeds MySQL."""
    from sqlalchemy import create_engine

    from scripts.seed_mysql import build_rows, seed

    engine = create_engine(f"sqlite:///{tmp_path_factory.mktemp('business') / 'business.db'}")
    seed(engine, build_rows())
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def business_api_url(seeded_business_engine):
    """Base URL of the business API, served over real HTTP from the seeded database for the whole session."""
    from business_api.app import create_app
    from live_server import run_app_in_thread

    with run_app_in_thread(create_app(seeded_business_engine)) as url:
        yield url


@pytest.fixture(scope="session")
def business_http(business_api_url):
    """httpx client for the business API. trust_env is off, so system proxies are not used."""
    import httpx

    with httpx.Client(base_url=business_api_url, timeout=5.0, trust_env=False) as client:
        yield client


@pytest.fixture
def no_llm_network(monkeypatch):
    """Make both model clients fail at the network call, so no test reaches DeepSeek.

    - Phase-1 LLM extraction fails and uses its rule-based fallback, which is the real code path
      used when the model is unavailable.
    - The agent's DeepSeek client raises a non-retryable transport error, so the agent degrades
      at once. Tests that need model replies inject a scripted model through agent_runtime.
    """
    from src.agent.llm_service import LLMService
    from src.runtime.model import DeepSeekChatModel, ModelTransportError

    def unavailable(self, prompt):
        raise ConnectionError("LLM disabled for this test")

    def agent_unavailable(self, messages, tools, timeout_s):
        raise ModelTransportError("agent model disabled for this test")

    monkeypatch.setattr(LLMService, "_call_deepseek", unavailable)
    monkeypatch.setattr(DeepSeekChatModel, "complete", agent_unavailable)
