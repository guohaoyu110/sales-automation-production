"""SQLAlchemy tables for the business data (design.md, section 业务数据).

Only the business API and scripts/seed_mysql.py use these tables. Unit tests
build the same tables on SQLite.

Key columns use a binary collation on MySQL. Matching must be case-sensitive,
as in MockDataSource, which looks names up in dicts. The default MySQL
collation would make "B204" and "b204" equal.
"""

import datetime as dt
from typing import Any

from sqlalchemy import JSON, Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

KEY = String(64).with_variant(String(64, collation="utf8mb4_bin"), "mysql")
MONEY = Numeric(12, 2, asdecimal=False)
_TABLE_OPTIONS: dict[str, Any] = {"mysql_charset": "utf8mb4", "mysql_engine": "InnoDB"}


class Base(DeclarativeBase):
    pass


class PartRow(Base):
    __tablename__ = "parts"
    __table_args__ = (_TABLE_OPTIONS,)

    part_number: Mapped[str] = mapped_column(KEY, primary_key=True)
    description: Mapped[str] = mapped_column(String(255))
    base_price: Mapped[float] = mapped_column(MONEY)
    quantity_threshold: Mapped[int | None] = mapped_column(Integer, nullable=True)
    percentage_discount: Mapped[float | None] = mapped_column(Numeric(5, 4, asdecimal=False), nullable=True)
    inventory_level: Mapped[int] = mapped_column(Integer)
    low_stock_threshold: Mapped[int] = mapped_column(Integer)
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)


class CustomerRow(Base):
    __tablename__ = "customers"
    __table_args__ = (_TABLE_OPTIONS,)

    customer_id: Mapped[str] = mapped_column(KEY, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    loyalty_tier: Mapped[str] = mapped_column(String(16))
    join_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    total_spent: Mapped[float | None] = mapped_column(MONEY, nullable=True)
    order_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)


class OrderRow(Base):
    __tablename__ = "orders"
    __table_args__ = (_TABLE_OPTIONS,)

    order_id: Mapped[str] = mapped_column(KEY, primary_key=True)
    customer_id: Mapped[str] = mapped_column(KEY, ForeignKey("customers.customer_id"), index=True)
    # The column is named "date" in design.md. The attribute is order_date to avoid shadowing the type.
    order_date: Mapped[dt.date] = mapped_column("date", Date)
    status: Mapped[str] = mapped_column(String(20))
    total_amount: Mapped[float] = mapped_column(MONEY)
    carrier: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tracking_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    shipping_status: Mapped[str] = mapped_column(String(20))
    estimated_delivery: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    actual_delivery: Mapped[dt.date | None] = mapped_column(Date, nullable=True)


class OrderItemRow(Base):
    __tablename__ = "order_items"
    __table_args__ = (_TABLE_OPTIONS,)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(KEY, ForeignKey("orders.order_id"), index=True)
    part_number: Mapped[str] = mapped_column(KEY, ForeignKey("parts.part_number"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[float] = mapped_column(MONEY)
    total: Mapped[float] = mapped_column(MONEY)


class FitmentRow(Base):
    __tablename__ = "fitment"
    __table_args__ = (Index("ix_fitment_make_model", "make", "model"), _TABLE_OPTIONS)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    make: Mapped[str] = mapped_column(KEY)
    model: Mapped[str] = mapped_column(KEY)
    years: Mapped[list[int]] = mapped_column(JSON)
    engine_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    part_type: Mapped[str] = mapped_column(KEY)
    part_number: Mapped[str] = mapped_column(KEY, ForeignKey("parts.part_number"), index=True)
    # Not in the design.md column list. FitmentEntry carries a description, and it differs from the part description.
    description: Mapped[str] = mapped_column(String(255))
    confidence: Mapped[float] = mapped_column(Numeric(4, 2, asdecimal=False))
    notes: Mapped[str] = mapped_column(Text)
    installation_prerequisites: Mapped[list[str]] = mapped_column(JSON)
    recommended_accessories: Mapped[list[dict[str, Any]]] = mapped_column(JSON)


class ModificationRow(Base):
    __tablename__ = "modifications"
    __table_args__ = (Index("ix_modifications_make", "make"), _TABLE_OPTIONS)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    make: Mapped[str] = mapped_column(KEY)
    model: Mapped[str] = mapped_column(KEY)
    original_engine: Mapped[str] = mapped_column(String(64))
    common_swaps: Mapped[list[str]] = mapped_column(JSON)
    notes: Mapped[str] = mapped_column(Text)
