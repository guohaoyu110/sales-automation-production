"""Business API endpoints, served over HTTP from the seeded database."""

import json

import httpx
from sqlalchemy import create_engine

from business_api.app import create_app
from live_server import run_app_in_thread
from scripts.export_openapi import CONTRACT_PATH, generate_openapi


def test_part_lookup_returns_the_part_or_a_not_found_body(business_http):
    found = business_http.get("/v1/parts/BP-FJ40-78")
    assert found.status_code == 200
    assert found.json()["base_price"] == 289.99

    missing = business_http.get("/v1/parts/NO-SUCH-PART")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "not_found"


def test_parts_list_is_ordered_by_part_number(business_http):
    numbers = [part["part_number"] for part in business_http.get("/v1/parts").json()]
    assert len(numbers) == 15
    assert numbers == sorted(numbers)


def test_fitment_requires_make_and_model(business_http):
    assert business_http.get("/v1/fitment", params={"make": "ford"}).status_code == 422
    assert business_http.get("/v1/fitment", params={"make": "", "model": "mustang"}).status_code == 422


def test_fitment_filters_by_normalized_part_type(business_http):
    response = business_http.get(
        "/v1/fitment", params={"make": "Toyota", "model": "FJ40", "part_type": "Body Panels"}
    )
    assert response.status_code == 200
    assert [entry["part_number"] for entry in response.json()] == ["BP-FJ40-78"]


def test_modifications_match_the_model_inside_the_query(business_http):
    inside = business_http.get("/v1/modifications", params={"make": "toyota", "model": "land_cruiser_fj60"})
    assert [record["model"] for record in inside.json()] == ["fj60"]

    other = business_http.get("/v1/modifications", params={"make": "toyota", "model": "fj40"})
    assert other.json() == []


def test_orders_come_newest_first_with_items_in_order(business_http):
    orders = business_http.get("/v1/customers/cust_001/orders").json()
    assert [order["order_id"] for order in orders] == ["ord_20240120_001", "ord_20231015_002"]
    assert [item["part_number"] for item in orders[0]["items"]] == [
        "SUS-FJ40-HD",
        "BP-FJ40-78",
        "INSTALL-KIT-FJ40",
    ]


def test_unknown_customer_returns_not_found_for_customer_and_orders(business_http):
    for path in ("/v1/customers/nobody", "/v1/customers/nobody/orders"):
        response = business_http.get(path)
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "not_found"


def test_customer_lookup_is_case_sensitive(business_http):
    assert business_http.get("/v1/customers/B204").status_code == 200
    assert business_http.get("/v1/customers/b204").status_code == 404


def test_database_outage_returns_503():
    unreachable = create_engine("sqlite:////nonexistent-directory-for-test/business.db")
    with run_app_in_thread(create_app(unreachable)) as url, httpx.Client(trust_env=False) as client:
        response = client.get(f"{url}/v1/parts")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "database_unavailable"


def test_committed_openapi_matches_the_app():
    committed = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert committed == generate_openapi(), "run venv/bin/python scripts/export_openapi.py to refresh the contract"
