"""sales_analysis: deterministic purchase metrics for one customer. No model is called.

Metrics are computed over non-cancelled orders:
- order_count and cumulative_amount (sum of order totals).
- average_order_amount = cumulative_amount / order_count.
- average_unit_price = sum of item totals / sum of item quantities.
- top_parts: ranked by the number of orders that contain the part, then by quantity, then by part number.
- repurchase_intervals_days: day gaps between consecutive order dates, in date order.
"""

from collections import Counter, defaultdict

from src.datasource.models import Order
from src.datasource.protocol import DataSource
from src.tools.schemas import PartUsage, SalesAnalysisInput, SalesAnalysisOutput

TOP_PARTS_LIMIT = 3


def sales_analysis(source: DataSource, request: SalesAnalysisInput) -> SalesAnalysisOutput:
    customer = source.get_customer(request.customer_id)
    if customer is None:
        return SalesAnalysisOutput(found=False, customer_id=request.customer_id)

    all_orders = source.get_orders(customer.customer_id)
    orders = [order for order in all_orders if order.status != "cancelled"]
    cancelled = len(all_orders) - len(orders)

    cumulative = sum(order.total_amount for order in orders)
    item_quantity = sum(item.quantity for order in orders for item in order.items)
    item_amount = sum(item.total for order in orders for item in order.items)

    dates = sorted(order.order_date for order in orders)
    intervals = [(later - earlier).days for earlier, later in zip(dates, dates[1:])]

    return SalesAnalysisOutput(
        found=True,
        customer_id=customer.customer_id,
        order_count=len(orders),
        cancelled_order_count=cancelled,
        cumulative_amount=cumulative,
        average_order_amount=cumulative / len(orders) if orders else None,
        average_unit_price=item_amount / item_quantity if item_quantity else None,
        first_order_date=dates[0] if dates else None,
        last_order_date=dates[-1] if dates else None,
        top_parts=_top_parts(orders),
        repurchase_intervals_days=intervals,
        average_repurchase_interval_days=sum(intervals) / len(intervals) if intervals else None,
    )


def _top_parts(orders: list[Order]) -> list[PartUsage]:
    quantity: Counter[str] = Counter()
    amount: defaultdict[str, float] = defaultdict(float)
    order_count: Counter[str] = Counter()
    for order in orders:
        order_count.update({item.part_number for item in order.items})
        for item in order.items:
            quantity[item.part_number] += item.quantity
            amount[item.part_number] += item.total

    ranked = sorted(quantity, key=lambda part: (-order_count[part], -quantity[part], part))
    return [
        PartUsage(
            part_number=part,
            order_count=order_count[part],
            quantity=quantity[part],
            amount=amount[part],
        )
        for part in ranked[:TOP_PARTS_LIMIT]
    ]
