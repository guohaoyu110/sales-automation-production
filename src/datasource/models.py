"""Records returned by a DataSource.

These models describe the data, not the tool I/O. Tools convert them into the
output models in src/tools/schemas.py.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LoyaltyTier = Literal["new", "regular", "vip"]
OrderStatus = Literal["processing", "shipped", "delivered", "cancelled"]
ShippingStatus = Literal["pending", "in_transit", "delivered", "returned"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class FitmentQuery(BaseModel):
    """Lookup key for fitment entries. Names are matched after normalize_key."""

    make: str = Field(min_length=1)
    model: str = Field(min_length=1)
    part_type: str | None = None


class RecommendedAccessory(_Record):
    part_number: str
    required: bool
    reason: str


class FitmentEntry(_Record):
    """One part that fits one make, model and (optionally) engine."""

    make: str
    model: str
    part_type: str
    part_number: str
    description: str
    confidence: float = Field(ge=0.0, le=1.0)
    notes: str = ""
    years: list[int] = Field(default_factory=list)
    engine_code: str | None = None
    installation_prerequisites: list[str] = Field(default_factory=list)
    recommended_accessories: list[RecommendedAccessory] = Field(default_factory=list)


class Part(_Record):
    part_number: str
    description: str
    base_price: float = Field(ge=0.0)
    inventory_level: int = Field(ge=0)
    low_stock_threshold: int = Field(ge=0)
    lead_time_days: int | None = Field(default=None, ge=0)


class Customer(_Record):
    customer_id: str
    name: str
    loyalty_tier: LoyaltyTier


class OrderItem(_Record):
    part_number: str
    quantity: int = Field(ge=1)
    unit_price: float = Field(ge=0.0)
    total: float = Field(ge=0.0)


class Order(_Record):
    order_id: str
    customer_id: str
    order_date: date
    status: OrderStatus
    total_amount: float = Field(ge=0.0)
    shipping_status: ShippingStatus
    carrier: str | None = None
    tracking_number: str | None = None
    estimated_delivery: date | None = None
    actual_delivery: date | None = None
    items: list[OrderItem] = Field(default_factory=list)


class Modification(_Record):
    """A known non-standard modification record."""

    make: str
    model: str
    original_engine: str
    common_swaps: list[str] = Field(default_factory=list)
    notes: str = ""
