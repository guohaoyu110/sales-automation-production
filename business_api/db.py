"""Engine construction for the business API and the seed script.

The connection string comes from MYSQL_URL (see .env.example). Error messages in
this module never include the URL, because it contains the database password.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import ArgumentError


class BusinessDbConfigError(RuntimeError):
    """MYSQL_URL is missing or cannot be parsed."""


def make_engine(url: str | None = None) -> Engine:
    """Create an engine from the given URL, or from MYSQL_URL when no URL is given."""
    if url is None:
        load_dotenv()
        url = os.getenv("MYSQL_URL", "").strip()
        if not url:
            raise BusinessDbConfigError("MYSQL_URL is not set")
    try:
        parsed = make_url(url)
    except ArgumentError as exc:
        raise BusinessDbConfigError("MYSQL_URL is not a valid SQLAlchemy URL") from exc
    connect_args: dict[str, str] = {}
    if parsed.get_backend_name() == "mysql":
        connect_args["charset"] = "utf8mb4"
    return create_engine(parsed, pool_pre_ping=True, connect_args=connect_args)
