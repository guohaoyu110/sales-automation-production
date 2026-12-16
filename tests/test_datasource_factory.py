"""Data source selection (requirement 4.1, 4.2) and HttpDataSource error handling."""

import socket

import pytest
from sqlalchemy import create_engine

from business_api.app import create_app
from live_server import run_app_in_thread
from src.datasource import (
    DataSourceConfigError,
    DataSourceError,
    DataSourceUnavailable,
    HttpDataSource,
    MockDataSource,
    create_data_source,
    create_data_source_from_env,
)


def test_unset_mode_uses_mock_data():
    assert isinstance(create_data_source(), MockDataSource)
    assert isinstance(create_data_source(mode="mock", business_api_url="http://127.0.0.1:8001"), MockDataSource)


@pytest.mark.parametrize("mode", ["test", "prod"])
def test_test_and_prod_need_a_business_api_url(mode):
    with pytest.raises(DataSourceConfigError, match="BUSINESS_API_URL"):
        create_data_source(mode=mode, business_api_url=None)
    with pytest.raises(DataSourceConfigError, match="BUSINESS_API_URL"):
        create_data_source(mode=mode, business_api_url="   ")


def test_test_and_prod_use_the_same_http_source():
    with create_data_source(mode="test", business_api_url="http://127.0.0.1:8001") as test_source:
        assert isinstance(test_source, HttpDataSource)
    with create_data_source(mode="prod", business_api_url="http://127.0.0.1:8001") as prod_source:
        assert isinstance(prod_source, HttpDataSource)


def test_unknown_mode_is_rejected():
    with pytest.raises(DataSourceConfigError, match="DATA_SOURCE"):
        create_data_source(mode="staging")


def test_url_must_be_http():
    with pytest.raises(DataSourceConfigError, match="http"):
        create_data_source(mode="prod", business_api_url="ftp://example.test")


def test_environment_selects_the_source(monkeypatch):
    # An empty value counts as unset. load_dotenv does not override variables that are already set.
    monkeypatch.setenv("DATA_SOURCE", "")
    monkeypatch.setenv("BUSINESS_API_URL", "")
    assert isinstance(create_data_source_from_env(), MockDataSource)

    monkeypatch.setenv("DATA_SOURCE", "prod")
    with pytest.raises(DataSourceConfigError, match="BUSINESS_API_URL"):
        create_data_source_from_env()


def _closed_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_unreachable_business_api_raises_a_clear_error():
    with HttpDataSource(f"http://127.0.0.1:{_closed_local_port()}") as source:
        with pytest.raises(DataSourceUnavailable, match="unreachable"):
            source.get_part("BP-FJ40-78")


def test_wrong_base_url_is_an_error_not_a_missing_part(business_api_url):
    # The API is served at the root, but this base URL adds a prefix. FastAPI answers 404 without the not_found code.
    with HttpDataSource(f"{business_api_url}/wrong-prefix") as source:
        with pytest.raises(DataSourceError) as excinfo:
            source.get_part("BP-FJ40-78")
        assert not isinstance(excinfo.value, DataSourceUnavailable)
        with pytest.raises(DataSourceError):
            source.get_orders("cust_001")


def test_database_outage_on_the_business_api_is_reported_as_unavailable(tmp_path):
    broken = create_engine(f"sqlite:///{tmp_path / 'missing-dir' / 'business.db'}")
    with run_app_in_thread(create_app(broken)) as url, HttpDataSource(url) as source:
        with pytest.raises(DataSourceUnavailable, match="503"):
            source.list_parts()
