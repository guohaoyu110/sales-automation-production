"""Data sources for business tools. See protocol.py for the shared interface.

MockDataSource reads mock_data JSON. HttpDataSource reads the business API (test and prod).
create_data_source picks one from DATA_SOURCE and BUSINESS_API_URL.
"""

from src.datasource.factory import DataSourceConfigError, create_data_source, create_data_source_from_env
from src.datasource.http import DataSourceError, DataSourceUnavailable, HttpDataSource
from src.datasource.mock import MockDataSource
from src.datasource.protocol import DataSource

__all__ = [
    "DataSource",
    "DataSourceConfigError",
    "DataSourceError",
    "DataSourceUnavailable",
    "HttpDataSource",
    "MockDataSource",
    "create_data_source",
    "create_data_source_from_env",
]
