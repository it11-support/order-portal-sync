from .config import (
    VELOCITY_WEIGHTS,
    CRITICAL_DAYS,
    WARNING_DAYS,
    HISTORY_DAYS,
)


def number(value):
    return float(value or 0)


def calculate_metrics(item: dict) -> dict:
    on_hand = number(item["on_hand"])
    committed = number(item["committed"])
    incoming = number(item["incoming"])

    sold_7 = number(item["sold_7"])
    sold_30 = number(item["sold_30"])
    sold_90 = number(item["sold_90"])

    customer_count = int(item.get("customer_count") or 0)
    invoice_count = int(item.get("invoice_count") or 0)
    active_days = int(item.get("active_sales_days") or 0)
    repeat_customers = int(item.get("repeat_customers") or 0)

    # Sales order activity
    order_count = int(item.get("order_count") or 0)
    active_order_days = int(item.get("active_order_days") or 0)
    ordered_90 = number(item.get("ordered_90"))
    avg_order_qty = number(item.get("avg_order_qty"))

    days_since_last_order = item.get("days_since_last_order")
    days_since_last_sale = item.get("days_since_last_sale")

    # Inventory
    available = on_hand - committed
    inventory_position = available + incoming

    # Historical daily demand
    avg_daily_7 = sold_7 / 7
    avg_daily_30 = sold_30 / 30
    avg_daily_90 = sold_90 / 90

    velocity = (
        avg_daily_7 * VELOCITY_WEIGHTS["7"]
        + avg_daily_30 * VELOCITY_WEIGHTS["30"]
        + avg_daily_90 * VELOCITY_WEIGHTS["90"]
    )

    # Stock coverage, not estimated stockout date
    days_of_stock = (
        max(available, 0) / velocity
        if velocity > 0
        else None
    )

    potential_days_of_stock = (
        max(inventory_position, 0) / velocity
        if velocity > 0
        else None
    )

    # Demand trend
    demand_trend = (
        avg_daily_7 / avg_daily_30
        if avg_daily_30 > 0
        else None
    )

    # Invoice activity
    avg_invoice_qty = (
        sold_90 / invoice_count
        if invoice_count > 0
        else 0
    )

    # Preserve existing invoice-based coverage
    order_coverage = (
        max(available, 0) / avg_invoice_qty
        if avg_invoice_qty > 0
        else None
    )

    # Actual SO-based coverage
    sales_order_coverage = (
        max(available, 0) / avg_order_qty
        if avg_order_qty > 0
        else None
    )

    # Customer activity
    repeat_ratio = (
        repeat_customers / customer_count
        if customer_count > 0
        else 0
    )

    sales_frequency = (
        active_days / HISTORY_DAYS
        if HISTORY_DAYS > 0
        else 0
    )

    order_frequency = active_order_days / 90

    # Historical demand presence
    has_demand = (
        sold_90 > 0
        or ordered_90 > 0
        or committed > 0
    )

    # Legacy coverage classification
    if not has_demand:
        risk = "NO_MOVEMENT"

    elif available <= 0:
        risk = "OUT_OF_STOCK"

    elif days_of_stock is None:
        risk = "WARNING"

    elif days_of_stock <= CRITICAL_DAYS:
        risk = "CRITICAL"

    elif days_of_stock <= WARNING_DAYS:
        risk = "WARNING"

    else:
        risk = "HEALTHY"

    return {
        **item,

        # Inventory
        "on_hand": on_hand,
        "committed": committed,
        "incoming": incoming,
        "available_stock": available,
        "inventory_position": inventory_position,

        # Demand
        "avg_daily_7": avg_daily_7,
        "avg_daily_30": avg_daily_30,
        "avg_daily_90": avg_daily_90,
        "sales_velocity": velocity,
        "demand_trend": demand_trend,
        "has_demand": has_demand,

        # Coverage
        "days_of_stock": days_of_stock,
        "potential_days_of_stock": potential_days_of_stock,
        "avg_invoice_qty": avg_invoice_qty,
        "order_coverage": order_coverage,
        "sales_order_coverage": sales_order_coverage,

        # Sales order activity
        "order_count": order_count,
        "active_order_days": active_order_days,
        "ordered_90": ordered_90,
        "avg_order_qty": avg_order_qty,
        "order_frequency": order_frequency,
        "days_since_last_order": days_since_last_order,
        "days_since_last_sale": days_since_last_sale,

        # Customers
        "customer_count": customer_count,
        "invoice_count": invoice_count,
        "repeat_customers": repeat_customers,
        "repeat_customer_ratio": repeat_ratio,
        "sales_frequency": sales_frequency,

        # Risk
        "stock_risk": risk,
    }