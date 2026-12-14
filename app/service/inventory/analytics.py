from .repository import fetch_inventory_data
from .metrics import calculate_metrics
from .policy import apply_policy
from .priority import rank_priority_products


RISK_PRIORITY = {
    "OUT_OF_STOCK": 0,
    "CRITICAL": 1,
    "WARNING": 2,
}


def analyze_inventory(connection):
    raw_items = fetch_inventory_data(connection)

    calculated = [
        apply_policy(calculate_metrics(item))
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

    stockout_watch = []

    for item in priority_items:
        risk = item["stock_risk"].upper()

        summary[risk.lower()] += 1

        if risk in RISK_PRIORITY:
            stockout_watch.append(item)

    stockout_watch.sort(
        key=lambda item: (
            RISK_PRIORITY[item["stock_risk"].upper()],
            item["days_of_stock"] if item["days_of_stock"] is not None else float("inf"),
            -item["priority_score"],
        )
    )

    return {
        "summary": summary,
        "stockout_watch": stockout_watch,
        "priority_products": priority_items,
        "above_target": [i for i in ranked if i["policy_status"] == "ABOVE_TARGET"],
        "no_movement_stock": [i for i in ranked if not i["has_demand"] and i["on_hand"] > 0],
    }