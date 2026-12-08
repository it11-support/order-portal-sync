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

    customer_count = item["customer_count"]
    invoice_count = item["invoice_count"]
    active_days = item["active_sales_days"]

    available = on_hand - committed

    avg_daily_7 = sold_7 / 7
    avg_daily_30 = sold_30 / 30
    avg_daily_90 = sold_90 / 90

    velocity = (
        avg_daily_7 * VELOCITY_WEIGHTS["7"]
        + avg_daily_30 * VELOCITY_WEIGHTS["30"]
        + avg_daily_90 * VELOCITY_WEIGHTS["90"]
    )

    if available <= 0:
        days_of_stock = 0.0
    elif velocity > 0:
        days_of_stock = available / velocity
    else:
        days_of_stock = None

    demand_trend = (
        avg_daily_7 / avg_daily_30
        if avg_daily_30 > 0
        else None
    )

    avg_invoice_qty = (
        sold_90 / invoice_count
        if invoice_count > 0
        else 0
    )

    order_coverage = (
        max(available, 0) / avg_invoice_qty
        if avg_invoice_qty > 0
        else None
    )

    repeat_ratio = (
        item["repeat_customers"] / customer_count
        if customer_count > 0
        else 0
    )

    sales_frequency = active_days / HISTORY_DAYS

    inventory_position = available + incoming

    if available <= 0:
        risk = "OUT_OF_STOCK"

    elif days_of_stock is None:
        risk = "NO_MOVEMENT"

    elif days_of_stock <= CRITICAL_DAYS:
        risk = "CRITICAL"

    elif days_of_stock <= WARNING_DAYS:
        risk = "WARNING"

    else:
        risk = "HEALTHY"

    return {
        **item,

        "available_stock": available,
        "inventory_position": inventory_position,

        "avg_daily_7": avg_daily_7,
        "avg_daily_30": avg_daily_30,
        "avg_daily_90": avg_daily_90,

        "sales_velocity": velocity,
        "days_of_stock": days_of_stock,
        "demand_trend": demand_trend,

        "avg_invoice_qty": avg_invoice_qty,
        "order_coverage": order_coverage,

        "repeat_customer_ratio": repeat_ratio,
        "sales_frequency": sales_frequency,

        "stock_risk": risk,
    }