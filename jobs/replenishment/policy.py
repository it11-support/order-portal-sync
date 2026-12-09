from collections import defaultdict
from statistics import median, mean, NormalDist
from math import ceil, sqrt, isfinite, gcd
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import reduce

from psycopg2.extras import RealDictCursor

from jobs.base_sync import BaseSync

from .config import (
    WAREHOUSE_CODE,
    SAFETY_SERVICE_LEVEL,
)

from .repository import (
    fetch_purchase_order_history,
    fetch_purchase_quantity_history,
    fetch_demand,
)

from .demand import build_daily_series
from .purchase_history import analyze_purchase_quantities


MIN_PURCHASE_INTERVAL_SAMPLES = 5
MIN_PURCHASE_QUANTITY_SAMPLES = 10

def analyze_purchase_intervals(rows):
    grouped = defaultdict(set)

    for row in rows:
        key = (
            row["ItemCode"],
            row["SupplierCode"],
        )

        order_date = row["OrderDate"]

        if isinstance(order_date, str):
            order_date = date.fromisoformat(order_date[:10])

        elif isinstance(order_date, datetime):
            order_date = order_date.date()

        elif not isinstance(order_date, date):
            raise ValueError(
                f"Invalid OrderDate: {order_date!r}"
            )

        grouped[key].add(order_date)

    results = {}

    for key, dates in grouped.items():
        dates = sorted(dates)

        intervals = [
            (current - previous).days
            for previous, current in zip(
                dates,
                dates[1:],
            )
            if current > previous
        ]

        if not intervals:
            continue

        sample_count = len(intervals)
        median_days = median(intervals)

        results[key] = {
            "itemCode": key[0],
            "supplierCode": key[1],
            "sampleCount": sample_count,
            "minIntervalDays": min(intervals),
            "maxIntervalDays": max(intervals),
            "avgIntervalDays": mean(intervals),
            "medianIntervalDays": median_days,
            "suggestedReviewDays": (
                ceil(median_days)
                if sample_count >= MIN_PURCHASE_INTERVAL_SAMPLES
                else None
            ),
            "dataQuality": (
                "SUFFICIENT"
                if sample_count >= MIN_PURCHASE_INTERVAL_SAMPLES
                else "INSUFFICIENT"
            ),
        }

    return results


def fetch_replenishment_items(conn):
    query = """
        SELECT
            item_code,
            warehouse_code,
            supplier_code,
            procurement_method,
            daily_forecast,
            analysis
        FROM replenishment_results
        WHERE warehouse_code = %s
          AND procurement_method = 'PURCHASE'
        ORDER BY item_code
    """

    with conn.cursor(
        cursor_factory=RealDictCursor
    ) as cursor:
        cursor.execute(query, (WAREHOUSE_CODE,))
        return cursor.fetchall()


def resolve_lead_time(item):
    analysis = item.get("analysis") or {}
    supplier = analysis.get("supplier") or {}

    if supplier.get("supplierCode") != item["supplier_code"]:
        return None

    if supplier.get("dataQuality") != "SUFFICIENT_DATA":
      return None

    lead_time = supplier.get("suggestedLeadTimeDays")

    if lead_time is None:
        return None

    lead_time = ceil(float(lead_time))

    if not 1 <= lead_time <= 365:
        return None

    return lead_time


def build_policies( items,
    intervals,
    quantities,
    demand_history,
    as_of
):
    policies = []

    for item in items:
        item_code = item["item_code"]
        supplier_code = item["supplier_code"]

        key = (item_code, supplier_code)

        interval = intervals.get(key, {})
        quantity = quantities.get(key, {})

        lead_time = resolve_lead_time(item)

        # V5: new safety estimates are runtime-only; preserve stored policies.
        safety_days = None
        # V4: inferred review periods are runtime-only.
        review_days = None

        # V3 resolves inferred multiples at runtime from current master/history.
        # Do not persist inferred values as indistinguishable manual policies.
        order_multiple = None

        min_order_qty = quantity.get(
            "suggestedMOQ"
        )

        if (
            lead_time is not None
            and review_days is not None
            and lead_time + review_days > 365
        ):
            review_days = None

        if all(value is None for value in (
            lead_time,
            safety_days,
            review_days,
            min_order_qty,
            order_multiple,
        )):
            continue

        notes = (
            f"Historical supplier: {supplier_code}; "
            f"Lead time P95: {lead_time}; "
            f"Safety days: {safety_days}; "
            f"Service level: {SAFETY_SERVICE_LEVEL}; "
            f"Median PO interval: "
            f"{interval.get('medianIntervalDays')}; "
            f"Interval samples: "
            f"{interval.get('sampleCount', 0)}; "
            f"Order multiple candidate: {order_multiple}; "
            f"Quantity samples: "
            f"{quantity.get('sampleCount', 0)}; "
            f"Minimum observed quantity: "
            f"{quantity.get('minObservedQty')}"
        )

        policies.append((
            item_code,
            item["warehouse_code"],
            lead_time,
            safety_days,
            review_days,
            min_order_qty,
            order_multiple,
            True,
            notes,
        ))

    return policies


UPSERT_QUERY = """
    INSERT INTO replenishment_policies AS P (
        item_code,
        warehouse_code,
        lead_time_days,
        safety_days,
        review_days,
        min_order_qty,
        order_multiple,
        is_active,
        notes
    )
    VALUES %s

    ON CONFLICT (item_code, warehouse_code)
    DO UPDATE SET
        lead_time_days = COALESCE(
            P.lead_time_days,
            EXCLUDED.lead_time_days
        ),
        safety_days = COALESCE(
            P.safety_days,
            EXCLUDED.safety_days
        ),
        review_days = COALESCE(
            P.review_days,
            EXCLUDED.review_days
        ),
        min_order_qty = COALESCE(
            P.min_order_qty,
            EXCLUDED.min_order_qty
        ),
        order_multiple = COALESCE(
            P.order_multiple,
            EXCLUDED.order_multiple
        )

    WHERE P.is_active = TRUE
      AND (
          (
              P.lead_time_days IS NULL
              AND EXCLUDED.lead_time_days IS NOT NULL
          )
          OR
          (
              P.safety_days IS NULL
              AND EXCLUDED.safety_days IS NOT NULL
          )
          OR
          (
              P.review_days IS NULL
              AND EXCLUDED.review_days IS NOT NULL
          )
          OR
          (
              P.min_order_qty IS NULL
              AND EXCLUDED.min_order_qty IS NOT NULL
          )
          OR
          (
              P.order_multiple IS NULL
              AND EXCLUDED.order_multiple IS NOT NULL
          )
      )
      AND (
          COALESCE(
              P.lead_time_days,
              EXCLUDED.lead_time_days,
              0
          )
          +
          COALESCE(
              P.review_days,
              EXCLUDED.review_days,
              0
          )
      ) <= 365
"""

def resolve_safety_days(item):
    analysis = item.get("analysis") or {}

    demand = analysis.get("demand") or {}
    supplier = analysis.get("supplier") or {}

    if supplier.get("dataQuality") != "SUFFICIENT_DATA":
        return None

    if supplier.get("supplierCode") != item["supplier_code"]:
        return None

    if demand.get("demandPattern") not in (
        "SMOOTH",
        "ERRATIC",
    ):
        return None

    values = (
        demand.get("avgDailyDemand"),
        demand.get("dailyDemandStdDev"),
        supplier.get("avgLeadTimeDays"),
        supplier.get("leadTimeStdDevDays"),
        item.get("daily_forecast"),
    )

    if any(value is None for value in values):
        return None

    (
        avg_demand,
        demand_std,
        avg_lead_time,
        lead_time_std,
        daily_forecast,
    ) = map(float, values)

    if not all(isfinite(value) for value in (
        avg_demand,
        demand_std,
        avg_lead_time,
        lead_time_std,
        daily_forecast,
    )):
        return None

    if (
        avg_demand <= 0
        or daily_forecast <= 0
        or avg_lead_time < 0
        or demand_std < 0
        or lead_time_std < 0
    ):
        return None

    z = NormalDist().inv_cdf(
        SAFETY_SERVICE_LEVEL
    )

    safety_stock = z * sqrt(
        avg_lead_time * demand_std ** 2
        + avg_demand ** 2 * lead_time_std ** 2
    )

    safety_days = safety_stock / daily_forecast

    if not 0 <= safety_days <= 365:
        return None

    return round(safety_days, 4)

def resolve_empirical_safety_days(item, demand_rows, as_of):
    analysis = item.get("analysis") or {}
    demand = analysis.get("demand") or {}

    if demand.get("demandPattern") not in (
        "INTERMITTENT",
        "LUMPY",
    ):
        return None

    lead_time = resolve_lead_time(item)
    daily_forecast = float(item.get("daily_forecast") or 0)

    if lead_time is None or daily_forecast <= 0:
        return None

    if not demand_rows:
        return None

    series = build_daily_series(
        demand_rows,
        as_of,
    )

    daily_values = [
        float(row["total"])
        for row in series
    ]

    if not all(isfinite(v) and v >= 0 for v in daily_values):
        return None

    if sum(daily_values) <= 0 or len(daily_values) < lead_time:
        return None

    rolling_demands = [
        sum(daily_values[i:i + lead_time])
        for i in range(
            len(daily_values) - lead_time + 1
        )
    ]

    rolling_demands.sort()

    index = max(
        0,
        ceil(
            len(rolling_demands) * SAFETY_SERVICE_LEVEL
        ) - 1,
    )

    demand_quantile = rolling_demands[index]

    if item["item_code"] in ("73000106", "73000118", "03000001"):
        print(
            f"[SAFETY DEBUG] Item={item['item_code']}, "
            f"Rows={len(demand_rows)}, TotalDemand={sum(daily_values)}, "
            f"LeadTime={lead_time}, Forecast={daily_forecast}, "
            f"Quantile={demand_quantile}", flush=True,
        )

    safety_stock = max(
        0,
        demand_quantile - daily_forecast * lead_time,
    )

    safety_days = safety_stock / daily_forecast

    if not 0 <= safety_days <= 365:
        return None

    return round(safety_days, 4)


def sync():
    engine = BaseSync()

    sap_conn = None
    pg_conn = None

    try:
        pg_conn = engine.connect_postgres(
            connect_timeout=15
        )

        items = fetch_replenishment_items(pg_conn)

        if not items:
            print(
                "[POLICY] No replenishment items found",
                flush=True,
            )
            return 0

        sap_conn = engine.connect_mssql(
            login_timeout=15,
            timeout=180,
        )

        item_codes = list(dict.fromkeys(
            item["item_code"]
            for item in items
        ))

        order_history = []
        quantity_history = []
        demand_history = defaultdict(list)

        with sap_conn.cursor() as cursor:
            cursor.execute("SELECT CAST(GETDATE() AS DATE)")
            as_of = cursor.fetchone()[0]

        if isinstance(as_of, str):
            as_of = date.fromisoformat(as_of[:10])
        elif isinstance(as_of, datetime):
            as_of = as_of.date()

        batch_size = 200

        for offset in range(
            0,
            len(item_codes),
            batch_size,
        ):
            batch = item_codes[
                offset:offset + batch_size
            ]

            order_history.extend(
                fetch_purchase_order_history(
                    sap_conn,
                    batch,
                    warehouse=WAREHOUSE_CODE,
                )
            )

            quantity_history.extend(
                fetch_purchase_quantity_history(
                    sap_conn,
                    batch,
                    warehouse=WAREHOUSE_CODE,
                )
            )

            for row in fetch_demand(sap_conn, batch, warehouse=WAREHOUSE_CODE):
                demand_history[row["ItemCode"]].append(row)

        intervals = analyze_purchase_intervals(
            order_history
        )

        quantities = analyze_purchase_quantities(
            quantity_history
        )

        policies = build_policies(
            items,
            intervals,
            quantities,
            demand_history,
            as_of,
        )

        if not policies:
            print(
                "[POLICY] No eligible policies",
                flush=True,
            )
            return 0

        with pg_conn.cursor() as cursor:
            affected = engine.upsert_batches(
                cursor,
                UPSERT_QUERY,
                policies,
                batch_size=200,
            )

        pg_conn.commit()

        print(
            f"[POLICY] Items: {len(items)}, "
            f"Order history: {len(order_history)}, "
            f"Quantity history: {len(quantity_history)}, "
            f"Demand items: {len(demand_history)}, "
            f"Demand rows: {sum(map(len, demand_history.values()))}, "
            f"Interval groups: {len(intervals)}, "
            f"Quantity groups: {len(quantities)}, "
            f"Candidates: {len(policies)}, "
            f"Affected: {affected}",
            flush=True,
        )

        return affected

    except Exception:
        if pg_conn is not None:
            pg_conn.rollback()

        raise

    finally:
        if sap_conn is not None:
            sap_conn.close()

        if pg_conn is not None:
            pg_conn.close()