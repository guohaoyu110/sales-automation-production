"""inventory_pricing: unit rules, and consistency with the phase-1 InventoryPricingTool."""

import pytest

from src.datasource import MockDataSource
from src.tools.inventory import inventory_pricing_tool as phase1_tool
from src.tools.inventory_pricing import calculate_line_price, inventory_pricing, stock_status
from src.tools.schemas import InventoryPricingInput
from src.utils.config_manager import BusinessConfig

BUSINESS = BusinessConfig(bulk_threshold=10, bulk_discount=0.10, margin_redline=0.15, confidence_threshold=0.7)
CONSISTENCY_QUANTITIES = [1, 5, 10, 11, 12, 40]
CONSISTENCY_TIERS = ["new", "regular", "vip"]


def test_bulk_discount_starts_above_the_threshold_not_at_it():
    at_threshold = calculate_line_price(100.0, 10, 1.0, BUSINESS, margin_redline=0.15)
    above_threshold = calculate_line_price(100.0, 11, 1.0, BUSINESS, margin_redline=0.15)
    assert not at_threshold.bulk_discount_applied
    assert above_threshold.bulk_discount_applied
    assert above_threshold.final_price == pytest.approx(11 * 100.0 * 0.9)


def test_redline_flag_is_set_only_when_discount_exceeds_redline():
    assert not calculate_line_price(100.0, 1, 1.0, BUSINESS, margin_redline=0.15).exceeds_margin_redline
    assert calculate_line_price(100.0, 1, 0.8, BUSINESS, margin_redline=0.15).exceeds_margin_redline


@pytest.mark.parametrize(
    ("level", "quantity", "low_threshold", "expected"),
    [
        (0, 1, 5, ("out_of_stock", False)),
        (3, 4, 5, ("out_of_stock", False)),
        (3, 3, 5, ("low_stock", True)),
        (5, 2, 5, ("in_stock", True)),
    ],
)
def test_stock_status_boundaries(level, quantity, low_threshold, expected):
    assert stock_status(level, quantity, low_threshold) == expected


def test_unknown_part_is_reported_as_not_found():
    result = inventory_pricing(
        MockDataSource(), InventoryPricingInput(part_number="NO-SUCH-PART", quantity=1), BUSINESS
    )
    assert not result.found
    assert result.final_price is None
    assert result.stock_status is None
    assert result.stock_suggestion is None


def test_inventory_pricing_matches_phase1_results_for_every_part():
    """Same prices, discounts, stock and lead time as the phase-1 tool, for each part, tier and quantity.

    Both use get_config().business, so the comparison holds whatever BULK_* values are set.
    """
    source = MockDataSource()
    mismatches: list[str] = []
    checked = 0
    for part in source.list_parts():
        for quantity in CONSISTENCY_QUANTITIES:
            for tier in CONSISTENCY_TIERS:
                checked += 1
                old = phase1_tool.execute(part_number=part.part_number, quantity=quantity, loyalty_tier=tier).data
                new = inventory_pricing(
                    source,
                    InventoryPricingInput(part_number=part.part_number, quantity=quantity, loyalty_tier=tier),
                )
                pairs = {
                    "original_price": (old["price_calculation"]["original_price"], new.original_price),
                    "final_price": (old["price_calculation"]["final_price"], new.final_price),
                    "unit_price": (old["unit_price"], new.unit_price),
                    "bulk_discount_applied": (old["price_calculation"]["bulk_discount_applied"], new.bulk_discount_applied),
                    "bulk_discount_rate": (old["price_calculation"]["bulk_discount_rate"], new.bulk_discount_rate),
                    "loyalty_multiplier": (old["price_calculation"]["loyalty_multiplier"], new.loyalty_multiplier),
                    "total_discount_rate": (old["price_calculation"]["total_discount_rate"], new.total_discount_rate),
                    "exceeds_margin_redline": (old["price_calculation"]["exceeds_margin_redline"], new.exceeds_margin_redline),
                    "stock_status": (old["inventory_check"]["status"], new.stock_status),
                    "can_fulfill": (old["inventory_check"]["can_fulfill"], new.can_fulfill),
                    "inventory_level": (old["inventory_check"]["inventory_level"], new.inventory_level),
                    "lead_time_days": (old["inventory_check"]["lead_time_days"], new.lead_time_days),
                    "stock_suggestion": (old["inventory_check"]["suggestion"], new.stock_suggestion),
                }
                for field, (expected, actual) in pairs.items():
                    same = (
                        actual == pytest.approx(expected, rel=1e-12, abs=1e-12)
                        if isinstance(expected, float)
                        else actual == expected
                    )
                    if not same:
                        mismatches.append(f"{part.part_number} x{quantity} {tier} {field}: {expected} != {actual}")
    assert checked == len(source.list_parts()) * len(CONSISTENCY_QUANTITIES) * len(CONSISTENCY_TIERS)
    assert mismatches == []
