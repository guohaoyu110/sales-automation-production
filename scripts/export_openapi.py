"""Write the business API OpenAPI document to contracts/business_api.openapi.json.

The document does not depend on the database, so an in-memory SQLite engine is
used and MYSQL_URL is not needed. A unit test compares the committed file with
the generated document, so the contract cannot drift silently.

Usage: venv/bin/python scripts/export_openapi.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine  # noqa: E402

from business_api.app import create_app  # noqa: E402

CONTRACT_PATH = ROOT / "contracts" / "business_api.openapi.json"


def generate_openapi() -> dict:
    app = create_app(engine=create_engine("sqlite://"))
    return app.openapi()


def render(document: dict) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main() -> int:
    CONTRACT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONTRACT_PATH.write_text(render(generate_openapi()), encoding="utf-8")
    print(f"wrote {CONTRACT_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
