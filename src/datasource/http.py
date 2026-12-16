"""HttpDataSource: reads business data from a business API over HTTP.

Test and prod use this class. Only the base URL differs (BUSINESS_API_URL). The
responses are parsed into the same record models that MockDataSource returns, so
tools behave the same with either source.

Error handling:
- Connection errors, timeouts and 5xx responses raise DataSourceUnavailable.
- A 404 whose body has detail.code == "not_found" means the record is missing:
  the get methods return None, and get_orders returns [], as MockDataSource does.
- Any other 404 raises DataSourceError. This is what a wrong base URL returns.
"""

from typing import Any
from urllib.parse import quote

import httpx

from src.datasource.models import Customer, FitmentEntry, FitmentQuery, Modification, Order, Part

DEFAULT_TIMEOUT_S = 5.0


class DataSourceError(RuntimeError):
    """The business API returned a response this client cannot use."""


class DataSourceUnavailable(DataSourceError):
    """The business API cannot be reached, timed out, or failed on the server side."""


def _is_not_found(response: httpx.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        return False
    detail = body.get("detail") if isinstance(body, dict) else None
    return isinstance(detail, dict) and detail.get("code") == "not_found"


class HttpDataSource:
    """DataSource backed by the business API described in contracts/business_api.openapi.json."""

    def __init__(self, base_url: str, client: httpx.Client | None = None) -> None:
        base = base_url.strip().rstrip("/")
        if not base.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        self._base_url = base
        # trust_env=False: the business API is reached directly. httpx would otherwise send requests
        # through the system proxy (on macOS this turned 127.0.0.1 calls into 502 responses).
        self._owns_client = client is None
        self._client = client if client is not None else httpx.Client(timeout=DEFAULT_TIMEOUT_S, trust_env=False)

    def close(self) -> None:
        """Close the HTTP connection pool if this source created it. A client passed in is left open."""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "HttpDataSource":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _get(self, path: str, params: dict[str, str] | None = None) -> Any | None:
        """GET one path. Return the parsed body, or None when the record does not exist."""
        url = f"{self._base_url}{path}"
        try:
            response = self._client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise DataSourceUnavailable(
                f"business API unreachable at {self._base_url} ({type(exc).__name__})"
            ) from exc
        if response.status_code == 404 and _is_not_found(response):
            return None
        if response.status_code >= 500:
            raise DataSourceUnavailable(f"business API returned {response.status_code} for {path}")
        if response.status_code != 200:
            raise DataSourceError(f"business API returned {response.status_code} for {path}")
        try:
            return response.json()
        except ValueError as exc:
            raise DataSourceError(f"business API returned a non-JSON body for {path}") from exc

    def _list(self, path: str, params: dict[str, str] | None = None) -> list[Any]:
        body = self._get(path, params)
        if not isinstance(body, list):
            raise DataSourceError(f"business API returned no list for {path}")
        return body

    def get_fitment(self, query: FitmentQuery) -> list[FitmentEntry]:
        params = {"make": query.make, "model": query.model}
        if query.part_type:
            params["part_type"] = query.part_type
        return [FitmentEntry.model_validate(item) for item in self._list("/v1/fitment", params)]

    def get_part(self, part_number: str) -> Part | None:
        key = part_number.strip()
        if not key:
            return None
        body = self._get(f"/v1/parts/{quote(key, safe='')}")
        return None if body is None else Part.model_validate(body)

    def list_parts(self) -> list[Part]:
        return [Part.model_validate(item) for item in self._list("/v1/parts")]

    def get_customer(self, customer_id: str) -> Customer | None:
        key = customer_id.strip()
        if not key:
            return None
        body = self._get(f"/v1/customers/{quote(key, safe='')}")
        return None if body is None else Customer.model_validate(body)

    def get_orders(self, customer_id: str) -> list[Order]:
        key = customer_id.strip()
        if not key:
            return []
        body = self._get(f"/v1/customers/{quote(key, safe='')}/orders")
        if body is None:
            return []
        if not isinstance(body, list):
            raise DataSourceError("business API returned no list of orders")
        return [Order.model_validate(item) for item in body]

    def get_modifications(self, make: str, model: str) -> list[Modification]:
        if not make.strip() or not model.strip():
            return []
        items = self._list("/v1/modifications", {"make": make, "model": model})
        return [Modification.model_validate(item) for item in items]
