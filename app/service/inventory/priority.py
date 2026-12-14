from bisect import bisect_left, bisect_right

from .config import (
    PRIORITY_WEIGHTS,
    PRIORITY_PRODUCT_LIMIT,
)


def percentile(values: list, value: float) -> float:
    if len(values) <= 1:
        return 100.0

    left = bisect_left(values, value)
    right = bisect_right(values, value)

    average_rank = (left + right - 1) / 2

    return average_rank / (len(values) - 1) * 100


def rank_priority_products(items: list[dict]) -> list[dict]:
    if not items:
        return []

    customers = sorted(
        x["customer_count"] for x in items
    )

    active_days = sorted(
        x["active_sales_days"] for x in items
    )

    invoices = sorted(
        x["invoice_count"] for x in items
    )

    recency = sorted(
        -(x["days_since_last_sale"] if x["days_since_last_sale"] is not None else 91) for x in items
    )

    results = []

    for item in items:
        scores = {
            "customer_count": percentile(
                customers,
                item["customer_count"],
            ),

            "active_sales_days": percentile(
                active_days,
                item["active_sales_days"],
            ),

            "invoice_count": percentile(
                invoices,
                item["invoice_count"],
            ),

            "recency": percentile(
                recency,
                -(item["days_since_last_sale"] if item["days_since_last_sale"] is not None else 91),
            ),

            "repeat_customer_ratio":
                item["repeat_customer_ratio"] * 100,
        }

        score = sum(
            scores[key] * weight
            for key, weight in PRIORITY_WEIGHTS.items()
        )

        results.append({
            **item,
            "priority_score": score,
        })

    results.sort(
        key=lambda x: (
            -x["priority_score"],
            -x["customer_count"],
            x["item_code"],
        )
    )

    for rank, item in enumerate(results, start=1):
        item["priority_rank"] = rank

        item["is_priority"] = (
            rank <= PRIORITY_PRODUCT_LIMIT and item.get("has_demand", True)
        )

    return results