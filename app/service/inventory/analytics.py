from .repository import fetch_inventory_data
from .metrics import calculate_metrics
from .priority import rank_priority_products
from .config import DASHBOARD_ITEM_LIMIT


def analyze_inventory(connection):
    raw_items = fetch_inventory_data(connection)

    calculated = [
        calculate_metrics(item)
        for item in raw_items
    ]

    ranked = rank_priority_products(calculated)

    priority_items = [
        item for item in ranked
        if item["is_priority"]
    ]

    summary = {
        "total": len(priority_items),
        "healthy": 0,
        "warning": 0,
        "critical": 0,
        "out_of_stock": 0,
        "no_movement": 0,
    }

    for item in priority_items:
        risk = item["stock_risk"].lower()
        summary[risk] += 1

    stockout_watch = [
        item for item in priority_items
        if item["stock_risk"] in ("CRITICAL", "WARNING")
    ]

    stockout_watch.sort(
        key=lambda x: (
            x["days_of_stock"],
            -x["priority_score"],
        )
    )

    return {
        "summary": summary,
        "stockout_watch": stockout_watch,
        "priority_products": priority_items,
    }