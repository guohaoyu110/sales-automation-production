"""Test business API: serves the business data from MySQL over the contract in contracts/business_api.openapi.json.

Response models are the record models in src/datasource/models.py, the same
types MockDataSource returns. The contract is therefore the record shape itself.

Not-found responses use the body {"detail": {"code": "not_found", ...}}. HttpDataSource
relies on that code to tell a missing record from a wrong base URL (which returns
FastAPI's own 404 body).

Run locally with:
    venv/bin/python -m uvicorn business_api.app:create_app --factory --port 8001
"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from business_api.db import make_engine
from business_api.models import (
    CustomerRow,
    FitmentRow,
    ModificationRow,
    OrderItemRow,
    OrderRow,
    PartRow,
)
from src.datasource.models import (
    Customer,
    FitmentEntry,
    Modification,
    Order,
    OrderItem,
    Part,
    RecommendedAccessory,
)
from src.datasource.normalize import normalize_key


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def _not_found(resource: str, identifier: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "not_found", "resource": resource, "id": identifier},
    )


def _part(row: PartRow) -> Part:
    return Part(
        part_number=row.part_number,
        description=row.description,
        base_price=row.base_price,
        inventory_level=row.inventory_level,
        low_stock_threshold=row.low_stock_threshold,
        lead_time_days=row.lead_time_days,
    )


def _fitment(row: FitmentRow) -> FitmentEntry:
    return FitmentEntry(
        make=row.make,
        model=row.model,
        part_type=row.part_type,
        part_number=row.part_number,
        description=row.description,
        confidence=row.confidence,
        notes=row.notes,
        years=row.years,
        engine_code=row.engine_code,
        installation_prerequisites=row.installation_prerequisites,
        recommended_accessories=[RecommendedAccessory(**item) for item in row.recommended_accessories],
    )


def _modification(row: ModificationRow) -> Modification:
    return Modification(
        make=row.make,
        model=row.model,
        original_engine=row.original_engine,
        common_swaps=row.common_swaps,
        notes=row.notes,
    )


def _customer(row: CustomerRow) -> Customer:
    return Customer(customer_id=row.customer_id, name=row.name, loyalty_tier=row.loyalty_tier)


def create_app(engine: Engine | None = None) -> FastAPI:
    """Build the app. Without an engine, the engine is created from MYSQL_URL."""
    if engine is None:
        engine = make_engine()

    app = FastAPI(
        title="Business API (test)",
        version="1.0.0",
        description=(
            "Test business data API backed by MySQL. It serves the same records as "
            "the production business API, so the same HttpDataSource works for both."
        ),
    )
    app.state.engine = engine

    @app.exception_handler(OperationalError)
    def database_unavailable(_: Request, __: OperationalError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": {"code": "database_unavailable"}})

    @app.get("/health", summary="Database connectivity")
    def health(session: SessionDep) -> dict[str, str]:
        session.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/v1/fitment", response_model=list[FitmentEntry], summary="Parts that fit a make and model")
    def fitment(
        session: SessionDep,
        make: Annotated[str, Query(min_length=1)],
        model: Annotated[str, Query(min_length=1)],
        part_type: Annotated[str | None, Query(min_length=1)] = None,
    ) -> list[FitmentEntry]:
        statement = select(FitmentRow).where(
            FitmentRow.make == normalize_key(make),
            FitmentRow.model == normalize_key(model),
        )
        if part_type is not None:
            statement = statement.where(FitmentRow.part_type == normalize_key(part_type))
        rows = session.scalars(statement.order_by(FitmentRow.id)).all()
        return [_fitment(row) for row in rows]

    @app.get(
        "/v1/modifications",
        response_model=list[Modification],
        summary="Known non-standard modification records for a make and model",
    )
    def modifications(
        session: SessionDep,
        make: Annotated[str, Query(min_length=1)],
        model: Annotated[str, Query(min_length=1)],
    ) -> list[Modification]:
        # A record matches when its model appears inside the requested model name
        # (record "fj60" matches "land_cruiser_fj60"). This is the rule in MockDataSource.
        wanted_model = normalize_key(model)
        rows = session.scalars(
            select(ModificationRow)
            .where(ModificationRow.make == normalize_key(make))
            .order_by(ModificationRow.id)
        ).all()
        return [_modification(row) for row in rows if row.model and row.model in wanted_model]

    @app.get("/v1/parts", response_model=list[Part], summary="All parts, ordered by part number")
    def list_parts(session: SessionDep) -> list[Part]:
        rows = session.scalars(select(PartRow).order_by(PartRow.part_number)).all()
        return [_part(row) for row in rows]

    @app.get("/v1/parts/{part_number}", response_model=Part, summary="One part by exact part number")
    def get_part(part_number: str, session: SessionDep) -> Part:
        key = part_number.strip()
        row = session.get(PartRow, key)
        if row is None:
            raise _not_found("part", key)
        return _part(row)

    @app.get("/v1/customers/{customer_id}", response_model=Customer, summary="One customer by exact id")
    def get_customer(customer_id: str, session: SessionDep) -> Customer:
        key = customer_id.strip()
        row = session.get(CustomerRow, key)
        if row is None:
            raise _not_found("customer", key)
        return _customer(row)

    @app.get(
        "/v1/customers/{customer_id}/orders",
        response_model=list[Order],
        summary="All orders of a customer, newest first, with their items in insertion order",
    )
    def get_customer_orders(customer_id: str, session: SessionDep) -> list[Order]:
        key = customer_id.strip()
        customer = session.get(CustomerRow, key)
        if customer is None:
            raise _not_found("customer", key)
        order_rows = session.scalars(
            select(OrderRow)
            .where(OrderRow.customer_id == key)
            .order_by(OrderRow.order_date.desc(), OrderRow.order_id)
        ).all()
        item_rows = session.scalars(
            select(OrderItemRow)
            .where(OrderItemRow.order_id.in_([row.order_id for row in order_rows]))
            .order_by(OrderItemRow.id)
        ).all()
        items_by_order: dict[str, list[OrderItem]] = {}
        for item in item_rows:
            items_by_order.setdefault(item.order_id, []).append(
                OrderItem(
                    part_number=item.part_number,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    total=item.total,
                )
            )
        return [
            Order(
                order_id=row.order_id,
                customer_id=row.customer_id,
                order_date=row.order_date,
                status=row.status,
                total_amount=row.total_amount,
                shipping_status=row.shipping_status,
                carrier=row.carrier,
                tracking_number=row.tracking_number,
                estimated_delivery=row.estimated_delivery,
                actual_delivery=row.actual_delivery,
                items=items_by_order.get(row.order_id, []),
            )
            for row in order_rows
        ]

    return app
