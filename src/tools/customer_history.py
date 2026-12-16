"""customer_history: customer tier, order summary, and the latest order's shipping status.

Counts include every order, cancelled ones too, which matches the phase-1 CustomerHistoryTool.
sales_analysis excludes cancelled orders from its metrics.
"""

from src.datasource.protocol import DataSource
from src.tools.schemas import (
    CustomerHistoryInput,
    CustomerHistoryOutput,
    LatestOrder,
)

_ACTIVE_SHIPPING = ("pending", "in_transit")


def customer_history(source: DataSource, request: CustomerHistoryInput) -> CustomerHistoryOutput:
    customer = source.get_customer(request.customer_id)
    if customer is None:
        return CustomerHistoryOutput(found=False, customer_id=request.customer_id)

    orders = source.get_orders(customer.customer_id)
    latest = max(orders, key=lambda order: order.order_date, default=None)
    return CustomerHistoryOutput(
        found=True,
        customer_id=customer.customer_id,
        name=customer.name,
        loyalty_tier=customer.loyalty_tier,
        order_count=len(orders),
        total_order_amount=sum(order.total_amount for order in orders),
        latest_order=(
            LatestOrder(
                order_id=latest.order_id,
                order_date=latest.order_date,
                status=latest.status,
                shipping_status=latest.shipping_status,
                carrier=latest.carrier,
                tracking_number=latest.tracking_number,
                estimated_delivery=latest.estimated_delivery,
                actual_delivery=latest.actual_delivery,
            )
            if latest is not None
            else None
        ),
        active_shipment_order_ids=[
            order.order_id
            for order in orders
            if order.status != "cancelled" and order.shipping_status in _ACTIVE_SHIPPING
        ],
    )
