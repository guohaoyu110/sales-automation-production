"""Input and output models for the 8 business tools, plus the ToolResult envelope.

Input models forbid extra fields, so an argument the schema does not define
fails validation before any tool runs.

Note: src/tools/base.py (phase 1) also defines a ToolResult. This module's
ToolResult is the one used by the v2 tool backends.
"""

from datetime import date
from typing import Annotated, Any, Literal, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

LoyaltyTier = Literal["new", "regular", "vip"]
StockStatus = Literal["in_stock", "low_stock", "out_of_stock"]

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]

_STRICT = ConfigDict(extra="forbid")


# fitment_lookup -------------------------------------------------------------

class FitmentLookupInput(BaseModel):
    model_config = _STRICT

    make: NonEmptyStr
    model: NonEmptyStr
    year: int = Field(ge=1900, le=2100)
    part_type: NonEmptyStr
    engine: str | None = Field(default=None, max_length=100)


class FitmentLookupOutput(BaseModel):
    found: bool
    part_number: str | None = None
    description: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    engine_code: str | None = None
    # True: engine confirmed. False: engine not confirmed or not matched. None: model has no engine variants.
    engine_match: bool | None = None
    # None when the entry has no year list.
    year_in_range: bool | None = None
    notes: str | None = None


# install_rules_lookup -------------------------------------------------------

class InstallRulesInput(BaseModel):
    model_config = _STRICT

    make: NonEmptyStr
    model: NonEmptyStr
    part_type: NonEmptyStr
    engine: str | None = Field(default=None, max_length=100)


class AccessoryRecommendation(BaseModel):
    part_number: str
    required: bool
    reason: str


class InstallRulesOutput(BaseModel):
    found: bool
    part_number: str | None = None
    installation_prerequisites: list[str] = Field(default_factory=list)
    recommended_accessories: list[AccessoryRecommendation] = Field(default_factory=list)


# modification_lookup --------------------------------------------------------

class ModificationLookupInput(BaseModel):
    model_config = _STRICT

    make: NonEmptyStr
    model: NonEmptyStr


class ModificationRecord(BaseModel):
    model: str
    original_engine: str
    common_swaps: list[str] = Field(default_factory=list)
    notes: str = ""


class ModificationLookupOutput(BaseModel):
    found: bool
    records: list[ModificationRecord] = Field(default_factory=list)


# manual_search --------------------------------------------------------------

class ManualSearchInput(BaseModel):
    model_config = _STRICT

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    top_k: int = Field(default=3, ge=1, le=5)


class ManualHit(BaseModel):
    document: str
    section: str
    snippet: str
    score: float
    source_label: str


class ManualSearchOutput(BaseModel):
    query: str
    hits: list[ManualHit] = Field(default_factory=list)


# inventory_pricing ----------------------------------------------------------

class InventoryPricingInput(BaseModel):
    model_config = _STRICT

    part_number: NonEmptyStr
    quantity: int = Field(ge=1, le=100000)
    loyalty_tier: LoyaltyTier = "new"


class InventoryPricingOutput(BaseModel):
    found: bool
    part_number: str
    description: str | None = None
    quantity: int
    loyalty_tier: LoyaltyTier
    base_price: float | None = None
    original_price: float | None = None
    final_price: float | None = None
    unit_price: float | None = None
    loyalty_multiplier: float | None = None
    bulk_discount_applied: bool = False
    bulk_discount_rate: float = 0.0
    total_discount_rate: float | None = None
    margin_redline: float | None = None
    exceeds_margin_redline: bool = False
    stock_status: StockStatus | None = None
    inventory_level: int | None = None
    can_fulfill: bool = False
    lead_time_days: int | None = None
    # Suggestion text worded as in the phase-1 tool, e.g. "库存充足，可立即发货". None when the part is not found.
    stock_suggestion: str | None = None


# customer_history -----------------------------------------------------------

class CustomerHistoryInput(BaseModel):
    model_config = _STRICT

    customer_id: NonEmptyStr


class LatestOrder(BaseModel):
    order_id: str
    order_date: date
    status: str
    shipping_status: str
    carrier: str | None = None
    tracking_number: str | None = None
    estimated_delivery: date | None = None
    actual_delivery: date | None = None


class CustomerHistoryOutput(BaseModel):
    found: bool
    customer_id: str
    name: str | None = None
    loyalty_tier: LoyaltyTier | None = None
    # Counts every order, including cancelled ones.
    order_count: int = 0
    total_order_amount: float = 0.0
    latest_order: LatestOrder | None = None
    # Orders that are not cancelled and whose shipping is pending or in transit.
    active_shipment_order_ids: list[str] = Field(default_factory=list)


# sales_analysis -------------------------------------------------------------

class SalesAnalysisInput(BaseModel):
    model_config = _STRICT

    customer_id: NonEmptyStr


class PartUsage(BaseModel):
    part_number: str
    order_count: int
    quantity: int
    amount: float


class SalesAnalysisOutput(BaseModel):
    found: bool
    customer_id: str
    # Metrics below exclude cancelled orders, which are counted separately.
    order_count: int = 0
    cancelled_order_count: int = 0
    cumulative_amount: float = 0.0
    average_order_amount: float | None = None
    # Item amount divided by item quantity, over all non-cancelled order items.
    average_unit_price: float | None = None
    first_order_date: date | None = None
    last_order_date: date | None = None
    top_parts: list[PartUsage] = Field(default_factory=list)
    repurchase_intervals_days: list[int] = Field(default_factory=list)
    average_repurchase_interval_days: float | None = None


# report_generation ----------------------------------------------------------

class QuoteLine(BaseModel):
    part_number: str
    description: str
    quantity: int = Field(ge=1)
    unit_price: float = Field(ge=0.0)
    line_total: float = Field(ge=0.0)
    stock_status: StockStatus


class CustomerAnalysisReportInput(BaseModel):
    model_config = _STRICT

    report_type: Literal["customer_analysis"]
    customer_id: NonEmptyStr
    customer_name: NonEmptyStr
    loyalty_tier: LoyaltyTier
    analysis: SalesAnalysisOutput

    @model_validator(mode="after")
    def _analysis_must_be_found(self) -> "CustomerAnalysisReportInput":
        if not self.analysis.found:
            raise ValueError("analysis must come from a customer that was found")
        return self


class QuoteReportInput(BaseModel):
    model_config = _STRICT

    report_type: Literal["quote"]
    customer_id: NonEmptyStr
    lines: list[QuoteLine] = Field(min_length=1)
    original_total: float = Field(ge=0.0)
    final_total: float = Field(ge=0.0)
    total_discount_rate: float = Field(ge=0.0, le=1.0)
    exceeds_margin_redline: bool


class FollowUpReportInput(BaseModel):
    model_config = _STRICT

    report_type: Literal["follow_up"]
    scenario: Literal["missing_engine", "low_confidence", "non_standard_mod", "bulk_purchase"]


ReportRequest = Union[CustomerAnalysisReportInput, QuoteReportInput, FollowUpReportInput]
ReportRequestAdapter: TypeAdapter[ReportRequest] = TypeAdapter(
    Annotated[ReportRequest, Field(discriminator="report_type")]
)


class ReportGenerationOutput(BaseModel):
    report_type: str
    title: str
    content: str


# Result envelope ------------------------------------------------------------

class ToolResult(BaseModel):
    """Result of one tool call, as returned by every tool backend.

    A successful result carries the serialized output model. A failed result carries
    an error type and message.
    """

    model_config = _STRICT

    tool_name: str
    ok: bool
    output: dict[str, Any] | None = None
    error_type: str | None = None
    error_message: str | None = None

    @model_validator(mode="after")
    def _check_shape(self) -> "ToolResult":
        if self.ok and (self.output is None or self.error_type is not None):
            raise ValueError("a successful ToolResult needs output and no error")
        if not self.ok and (self.error_type is None or self.output is not None):
            raise ValueError("a failed ToolResult needs error_type and no output")
        return self

    @classmethod
    def success(cls, tool_name: str, output: BaseModel) -> "ToolResult":
        return cls(tool_name=tool_name, ok=True, output=output.model_dump(mode="json"))

    @classmethod
    def failure(cls, tool_name: str, error_type: str, error_message: str) -> "ToolResult":
        return cls(
            tool_name=tool_name,
            ok=False,
            error_type=error_type,
            error_message=error_message,
        )
