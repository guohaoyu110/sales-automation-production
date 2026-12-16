"""Choose the data source from configuration.

DATA_SOURCE selects the mode:
- mock (default when unset): MockDataSource reads mock_data JSON.
- test: HttpDataSource at BUSINESS_API_URL (the test business API, backed by MySQL).
- prod: HttpDataSource at BUSINESS_API_URL (the production business API).

test and prod use the same client and the same setting. Only the server behind the
URL differs. When DATA_SOURCE is test or prod and BUSINESS_API_URL is missing or is
not an http(s) URL, creating the source fails. It never falls back to mock data.
"""

import os

from dotenv import load_dotenv

from src.datasource.http import HttpDataSource
from src.datasource.mock import MockDataSource
from src.datasource.protocol import DataSource

MODES = ("mock", "test", "prod")


class DataSourceConfigError(RuntimeError):
    """The data source configuration is invalid. The message names the setting, not its value."""


def create_data_source(mode: str | None = None, business_api_url: str | None = None) -> DataSource:
    chosen = (mode or "mock").strip().lower()
    if chosen not in MODES:
        raise DataSourceConfigError(f"DATA_SOURCE must be one of {', '.join(MODES)}, got {chosen!r}")
    if chosen == "mock":
        return MockDataSource()
    url = (business_api_url or "").strip()
    if not url:
        raise DataSourceConfigError(f"DATA_SOURCE={chosen} requires BUSINESS_API_URL to be set")
    try:
        return HttpDataSource(url)
    except ValueError as exc:
        raise DataSourceConfigError("BUSINESS_API_URL must start with http:// or https://") from exc


def create_data_source_from_env() -> DataSource:
    """Read DATA_SOURCE and BUSINESS_API_URL from the environment (and .env) and create the source."""
    load_dotenv()
    return create_data_source(os.getenv("DATA_SOURCE"), os.getenv("BUSINESS_API_URL"))
