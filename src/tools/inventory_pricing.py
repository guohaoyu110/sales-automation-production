"""inventory_pricing: stock status and line price, using the phase-1 rules.

The rules match the phase-1 InventoryPricingTool in src/tools/inventory.py:
1. original price = base price * quantity.
2. Loyalty multiplier from the tier table: new 1.0, regular 0.95, vip 0.90.
3. When quantity is above the bulk threshold (BULK_THRESHOLD, default 10), the
   bulk discount (BULK_DISCOUNT, default 10%) is applied after the multiplier.
4. Total discount rate = 1 - final / original. Above the margin redline
   (default 15%), exceeds_margin_redline is True.

Stock:
- level <= 0, or level below the requested quantity: out_of_stock, cannot fulfill.
- level below the low-stock threshold: low_stock, can fulfill.
- otherwise: in_stock.
stock_suggestion carries the phase-1 suggestion text for the same branches.

Only this tool and the deterministic workflow nodes calculate prices (requirement 3.5).

The loyalty multipliers and the default lead time are pricing policy, not business
data, so they live here instead of in the data source. The margin redline comes from
BusinessConfig, the same setting the workflow uses for the approval decision.
"""

from dataclasses import dataclass

from src.datasource.protocol import DataSource
from src.tools.schemas import InventoryPricingInput, InventoryPricingOutput
from src.utils.config_manager import BusinessConfig, get_config

LOYALTY_MULTIPLIERS: dict[str, float] = {"new": 1.0, "regular": 0.95, "vip": 0.90}
DEFAULT_LEAD_TIME_DAYS = 14


@dataclass(frozen=True)
class LinePrice:
    original_price: float
    final_price: float
    unit_price: float
    loyalty_multiplier: float
    bulk_discount_applied: bool
    bulk_discount_rate: float
    total_discount_rate: float
    exceeds_margin_redline: bool


def calculate_line_price(
    base_price: float,
    quantity: int,
    loyalty_multiplier: float,
    business: BusinessConfig,
    margin_redline: float,
) -> LinePrice:
    original = base_price * quantity
    bulk = quantity > business.bulk_threshold
    if bulk:
        final = original * loyalty_multiplier * (1 - business.bulk_discount)
    else:
        final = original * loyalty_multiplier
    discount_rate = 1 - final / original if original > 0 else 0.0
    return LinePrice(
        original_price=original,
        final_price=final,
        unit_price=final / quantity,
        loyalty_multiplier=loyalty_multiplier,
        bulk_discount_applied=bulk,
        bulk_discount_rate=business.bulk_discount if bulk else 0.0,
        total_discount_rate=discount_rate,
        exceeds_margin_redline=discount_rate > margin_redline,
    )


def stock_status(inventory_level: int, quantity: int, low_stock_threshold: int) -> tuple[str, bool]:
    """Return (status, can_fulfill) for a requested quantity."""
    if inventory_level <= 0 or inventory_level < quantity:
        return "out_of_stock", False
    if inventory_level < low_stock_threshold:
        return "low_stock", True
    return "in_stock", True


def stock_suggestion(inventory_level: int, quantity: int, low_stock_threshold: int, lead_time_days: int) -> str:
    """Suggestion text for the stock check. Same branch order and wording as InventoryPricingTool._check_inventory."""
    if inventory_level <= 0:
        return f"缺货，预计交货期: {lead_time_days}天"
    if inventory_level < quantity:
        return f"库存不足（现有 {inventory_level} 个，需求 {quantity} 个），预计交货期: {lead_time_days}天"
    if inventory_level < low_stock_threshold:
        return f"库存紧张（仅剩 {inventory_level} 个），建议及时补货"
    return "库存充足，可立即发货"


def inventory_pricing(
    source: DataSource,
    request: InventoryPricingInput,
    business: BusinessConfig | None = None,
) -> InventoryPricingOutput:
    part = source.get_part(request.part_number)
    if part is None:
        return InventoryPricingOutput(
            found=False,
            part_number=request.part_number,
            quantity=request.quantity,
            loyalty_tier=request.loyalty_tier,
        )

    multiplier = LOYALTY_MULTIPLIERS.get(request.loyalty_tier, 1.0)
    settings = business if business is not None else get_config().business
    price = calculate_line_price(
        base_price=part.base_price,
        quantity=request.quantity,
        loyalty_multiplier=multiplier,
        business=settings,
        margin_redline=settings.margin_redline,
    )
    status, can_fulfill = stock_status(part.inventory_level, request.quantity, part.low_stock_threshold)
    lead_time = part.lead_time_days if part.lead_time_days is not None else DEFAULT_LEAD_TIME_DAYS
    suggestion = stock_suggestion(part.inventory_level, request.quantity, part.low_stock_threshold, lead_time)

    return InventoryPricingOutput(
        found=True,
        part_number=part.part_number,
        description=part.description,
        quantity=request.quantity,
        loyalty_tier=request.loyalty_tier,
        base_price=part.base_price,
        original_price=price.original_price,
        final_price=price.final_price,
        unit_price=price.unit_price,
        loyalty_multiplier=price.loyalty_multiplier,
        bulk_discount_applied=price.bulk_discount_applied,
        bulk_discount_rate=price.bulk_discount_rate,
        total_discount_rate=price.total_discount_rate,
        margin_redline=settings.margin_redline,
        exceeds_margin_redline=price.exceeds_margin_redline,
        stock_status=status,
        inventory_level=part.inventory_level,
        can_fulfill=can_fulfill,
        lead_time_days=lead_time,
        stock_suggestion=suggestion,
    )
