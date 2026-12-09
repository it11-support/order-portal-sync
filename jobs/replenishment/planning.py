import math

from collections import defaultdict
from datetime import date, datetime, timedelta

from .config import PLANNING_HORIZON_DAYS
from .purchase_history import resolve_order_multiple
from .review_period import resolve_review_period


# ==================================================
# HELPERS
# ==================================================

def _number(value):
    return float(value) if value is not None else 0.0


def _to_date(value):
    if value is None:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    return date.fromisoformat(str(value)[:10])


def _ceil_multiple(qty, multiple):
    if multiple <= 0:
        raise ValueError("Invalid order multiple")

    return math.ceil(qty / multiple) * multiple


# ==================================================
# PLANNING POLICY
# ==================================================

def resolve_policy(item, policy=None):
    policy = policy or {}

    method = item["procurement"][
        "effectiveProcurementMethod"
    ]

    supplier = item.get("supplier") or {}

    lead_time = policy.get("leadTimeDays")
    lead_time_source = "MANUAL"

    if lead_time is None and method == "PURCHASE":
        lead_time = supplier.get(
            "suggestedLeadTimeDays"
        )

        lead_time_source = supplier.get("leadTimeSource", "SUPPLIER_HISTORY")

    values = {
        "leadTimeDays": lead_time,
        "safetyDays": policy.get("safetyDays"),
        "reviewDays": policy.get("reviewDays"),
        "minOrderQty": policy.get("minOrderQty"),
        "orderMultiple": policy.get("orderMultiple"),
    }

    review_reference = None
    multiple_reference = None
    if method == "PURCHASE":
        review_reference = resolve_review_period(item, values["reviewDays"], lead_time)
        values["reviewDays"] = review_reference["value"]
        multiple_reference = resolve_order_multiple(item, values["orderMultiple"])
        values["orderMultiple"] = multiple_reference["value"]

    flags = []

    required = {
        "leadTimeDays": "MISSING_LEAD_TIME",
        "safetyDays": "MISSING_SAFETY_POLICY",
        "reviewDays": "MISSING_REVIEW_POLICY",
        "orderMultiple": "MISSING_ORDER_MULTIPLE",
    }

    # Production batch minimum remains a separate constraint.
    if method == "PRODUCTION":
        required["minOrderQty"] = "MISSING_MOQ_POLICY"

    for key, flag in required.items():
        if values[key] is None:
            flags.append(flag)
            continue

        value = float(values[key])

        if not math.isfinite(value) or value < 0:
            raise ValueError(
                f"Invalid policy: {key}"
            )

        values[key] = value

    for key in ("reviewDays", "orderMultiple"):
        value = values[key]

        if value is not None and value <= 0:
            raise ValueError(
                f"Invalid policy: {key}"
            )

    for key in ("leadTimeDays", "reviewDays"):
        if values[key] is not None:
            values[key] = math.ceil(values[key])

    return {
        **values,
        **{key: policy[key] for key in ("safetySource", "storedSafetyDays",
            "adaptiveSafetyDays", "effectiveSafetyDays", "safetyPolicyPersisted",
            "safetyUpliftAuthorization", "storedReviewDays", "effectiveReviewDays",
            "supplierReviewDays", "reviewPolicyPersisted", "historyDays", "recentDemand365",
            "previousDemand365", "demandChangePercent", "demandStabilityPassed") if key in policy},
        "reviewDaysReference": review_reference,
        "reviewDaysSource": policy.get("reviewDaysSource") or (review_reference["source"] if review_reference else None),
        "reviewDaysQuality": review_reference["quality"] if review_reference else None,
        "orderMultipleReference": multiple_reference,
        "orderMultipleSource": multiple_reference["source"] if multiple_reference else None,
        "leadTimeSource": (
            lead_time_source
            if lead_time is not None
            else None
        ),
        "isValid": not flags,
        "flags": flags,
    }


# ==================================================
# SUPPLY SCHEDULE
# ==================================================

def build_supply_schedule(item, as_of):
    as_of = _to_date(as_of)

    schedule = defaultdict(float)

    details = []
    excluded = []

    # Outstanding purchase orders

    for row in item.get("purchaseOrders", []):
        qty = _number(row.get("IncomingQty"))

        expected_date = _to_date(
            row.get("ExpectedDate")
        )

        if qty <= 0:
            continue

        detail = {
            "type": "PURCHASE",
            "docEntry": row.get("DocEntry"),
            "docNum": row.get("DocNum"),
            "expectedDate": expected_date,
            "quantity": qty,
        }

        if (
            expected_date is None
            or expected_date < as_of
            or row.get("ArrivalStatus") not in (
                "EXPECTED",
                "DUE_TODAY",
            )
        ):
            excluded.append({
                **detail,
                "reason": row.get(
                    "ArrivalStatus",
                    "UNKNOWN_ETA",
                ),
            })

            continue

        schedule[expected_date] += qty
        details.append(detail)

    # Released production orders

    production = item.get("production") or {}

    for row in production.get("incoming", []):
        qty = _number(
            row.get("remainingQty")
        )

        expected_date = _to_date(
            row.get("expectedDate")
        )

        if qty <= 0:
            continue

        if (
            expected_date is None
            or expected_date < as_of
            or row.get("state") != "RELEASED"
        ):
            continue

        schedule[expected_date] += qty

        details.append({
            "type": "PRODUCTION",
            "docEntry": row.get("docEntry"),
            "docNum": row.get("docNum"),
            "expectedDate": expected_date,
            "quantity": qty,
        })

    return {
        "schedule": dict(schedule),
        "details": details,
        "excluded": excluded,
    }


# ==================================================
# COMMITTED DEMAND SCHEDULE
# ==================================================

def build_demand_schedule(item, as_of):
    as_of = _to_date(as_of)

    sales_schedule = defaultdict(float)
    production_schedule = defaultdict(float)

    flags = set()

    # Outstanding sales orders

    for row in item.get("salesOrders", []):
        qty = _number(
            row.get("CommittedQty")
        )

        if qty <= 0:
            continue

        required_date = _to_date(
            row.get("RequiredDate")
        )

        if required_date is None:
            flags.add("UNKNOWN_SALES_DUE_DATE")
            required_date = as_of

        elif required_date < as_of:
            flags.add("OVERDUE_SALES_ORDER")
            required_date = as_of

        sales_schedule[required_date] += qty

    # Production material commitments

    commitments = (
        item.get("productionCommitments") or {}
    )

    for row in commitments.get(
        "commitments",
        [],
    ):
        if row.get("state") in (
            "EXCLUDED",
            "INACTIVE",
        ):
            continue

        qty = _number(
            row.get("committedQty")
        )

        if qty <= 0:
            continue

        required_date = _to_date(
            row.get("requiredDate")
        )

        if required_date is None:
            flags.add(
                "UNKNOWN_PRODUCTION_DUE_DATE"
            )

            required_date = as_of

        elif required_date < as_of:
            flags.add(
                "OVERDUE_PRODUCTION_COMMITMENT"
            )

            required_date = as_of

        production_schedule[
            required_date
        ] += qty

    # Preserve unexplained SAP commitments.

    known_committed = (
        sum(sales_schedule.values())
        + sum(production_schedule.values())
    )

    planning_committed = _number(
        item["stock"].get(
            "planningCommitted"
        )
    )

    unresolved_committed = max(
        0.0,
        planning_committed - known_committed,
    )

    if unresolved_committed > 0.0001:
        flags.add("UNRESOLVED_COMMITMENT")

    return {
        "sales": dict(sales_schedule),
        "production": dict(production_schedule),
        "unresolvedCommitted":
            unresolved_committed,
        "flags": sorted(flags),
    }


# ==================================================
# DAILY STOCK PROJECTION
# ==================================================

def project_stock(
    on_hand,
    daily_forecast,
    supply_schedule,
    demand_schedule,
    as_of,
    horizon_days=PLANNING_HORIZON_DAYS,
    safety_stock=None,
):
    as_of = _to_date(as_of)

    if not 1 <= horizon_days <= 365:
        raise ValueError(
            "Invalid planning horizon"
        )

    daily_forecast = _number(
        daily_forecast
    )

    if (
        not math.isfinite(daily_forecast)
        or daily_forecast < 0
    ):
        raise ValueError(
            "Invalid daily forecast"
        )

    projected_stock = _number(on_hand)

    supply = supply_schedule["schedule"]

    sales = demand_schedule["sales"]

    production = demand_schedule[
        "production"
    ]

    unresolved = demand_schedule[
        "unresolvedCommitted"
    ]

    projection = []

    first_stockout_date = None
    first_safety_breach_date = None

    minimum_stock = projected_stock

    for offset in range(horizon_days):
        current_date = as_of + timedelta(
            days=offset
        )

        opening_stock = projected_stock

        incoming = supply.get(
            current_date,
            0.0,
        )

        sales_qty = sales.get(
            current_date,
            0.0,
        )

        production_qty = production.get(
            current_date,
            0.0,
        )

        known_demand = (
            sales_qty + production_qty
        )

        # Daily forecast consumption.
        #
        # Historical forecast already includes
        # sales and production consumption.
        #
        # Do not add full committed demand
        # on top of the same forecast.

        consumed_forecast = min(
            daily_forecast,
            known_demand,
        )

        residual_forecast = max(
            0.0,
            daily_forecast
            - consumed_forecast,
        )

        unresolved_qty = (
            unresolved
            if offset == 0
            else 0.0
        )

        total_demand = (
            known_demand
            + residual_forecast
            + unresolved_qty
        )

        projected_stock = (
            opening_stock
            + incoming
            - total_demand
        )

        minimum_stock = min(
            minimum_stock,
            projected_stock,
        )

        if (
            projected_stock <= 0
            and first_stockout_date is None
        ):
            first_stockout_date = current_date

        if (
            safety_stock is not None
            and projected_stock < safety_stock
            and first_safety_breach_date is None
        ):
            first_safety_breach_date = (
                current_date
            )

        projection.append({
            "date": current_date,

            "openingStock": opening_stock,

            "incoming": incoming,

            "salesCommitted": sales_qty,

            "productionCommitted":
                production_qty,

            "unresolvedCommitted":
                unresolved_qty,

            "forecastDemand":
                daily_forecast,

            "consumedForecast":
                consumed_forecast,

            "residualForecast":
                residual_forecast,

            "totalDemand": total_demand,

            "projectedStock":
                projected_stock,

            "shortageQty": max(
                0.0,
                -projected_stock,
            ),
        })

    return {
        "projection": projection,

        "firstStockoutDate":
            first_stockout_date,

        "firstSafetyBreachDate":
            first_safety_breach_date,

        "minimumProjectedStock":
            minimum_stock,

        "endingProjectedStock":
            projected_stock,
    }


# ==================================================
# SAFETY STOCK
# ==================================================

def calculate_safety_stock(
    daily_forecast,
    safety_days,
):
    return (
        daily_forecast * safety_days
    )


# ==================================================
# REORDER POINT
# ==================================================

def calculate_reorder_point(
    daily_forecast,
    lead_time_days,
    safety_stock,
):
    lead_time_demand = (
        daily_forecast
        * lead_time_days
    )

    return (
        lead_time_demand
        + safety_stock
    )


# ==================================================
# TARGET STOCK
# ==================================================

def calculate_target_stock(
    daily_forecast,
    lead_time_days,
    review_days,
    safety_stock,
):
    protection_period = (
        lead_time_days
        + review_days
    )

    return (
        daily_forecast
        * protection_period
        + safety_stock
    )


# ==================================================
# ORDER QUANTITY
# ==================================================

def calculate_order_quantity(
    required_qty,
    min_order_qty,
    order_multiple,
):
    if required_qty <= 0:
        return 0.0

    qty = max(
        required_qty,
        min_order_qty if min_order_qty is not None else 0.0,
    )

    return _ceil_multiple(
        qty,
        order_multiple,
    )


# ==================================================
# PLANNING ENGINE
# ==================================================

def analyze_planning(
    item,
    policy=None,
    as_of=None,
    horizon_days=PLANNING_HORIZON_DAYS,
):
    as_of = _to_date(
        as_of or date.today()
    )

    if not 1 <= horizon_days <= 365:
        raise ValueError(
            "Invalid planning horizon"
        )

    item_code = item["itemCode"]

    stock = item["stock"]

    demand = item["demand"]

    procurement = item["procurement"]

    method = procurement[
        "effectiveProcurementMethod"
    ]

    forecast = demand.get("forecast") or {}

    daily_forecast = forecast.get(
        "dailyForecast"
    )

    planning_policy = resolve_policy(
        item,
        policy,
    )

    flags = set(
        item.get("flags", [])
    )

    flags.update(
        planning_policy["flags"]
    )

    supply_schedule = build_supply_schedule(
        item,
        as_of,
    )

    demand_schedule = build_demand_schedule(
        item,
        as_of,
    )

    flags.update(
        demand_schedule["flags"]
    )

    result = {
        "itemCode": item_code,

        "procurementMethod": method,

        "dailyForecast": daily_forecast,

        "policy": planning_policy,

        "safetyStock": None,
        "reorderPoint": None,
        "targetStock": None,

        "expectedReplenishmentDate": None,

        "projectedStockAtArrival": None,

        "projectedStockAtTargetDate": None,

        "firstStockoutDate": None,
        "firstSafetyBreachDate": None,

        "daysUntilStockout": None,

        "rawRequiredQty": None,

        "suggestedQty": None,

        "suggestedPurchaseQty": None,
        "suggestedProductionQty": None,

        "estimatedPurchaseValue": None,

        "expediteCandidates": [],

        "action": "REVIEW_REQUIRED",
        "priority": "REVIEW",

        "projection": [],

        "flags": [],
    }

    # Missing forecast must not be treated
    # as zero demand.

    if daily_forecast is None:
        flags.add("MISSING_FORECAST")

        result["flags"] = sorted(flags)

        return result

    daily_forecast = float(
        daily_forecast
    )

    if (
        not math.isfinite(daily_forecast)
        or daily_forecast < 0
    ):
        raise ValueError(
            "Invalid daily forecast"
        )

    safety_stock = None

    safety_days = planning_policy[
        "safetyDays"
    ]

    if safety_days is not None:
        safety_stock = calculate_safety_stock(
            daily_forecast,
            safety_days,
        )

    result["safetyStock"] = safety_stock

    # Extend projection when supplier lead time
    # and review period exceed the default horizon.

    lead_time_days = planning_policy[
        "leadTimeDays"
    ]

    review_days = planning_policy[
        "reviewDays"
    ]

    projection_days = horizon_days

    if (
        lead_time_days is not None
        and review_days is not None
    ):
        projection_days = max(
            horizon_days,
            lead_time_days + review_days,
            lead_time_days + 1,
        )

    if projection_days > 365:
        raise ValueError(
            "Planning horizon exceeds 365 days"
        )

    projection = project_stock(
        on_hand=stock["onHand"],
        daily_forecast=daily_forecast,
        supply_schedule=supply_schedule,
        demand_schedule=demand_schedule,
        as_of=as_of,
        horizon_days=projection_days,
        safety_stock=safety_stock,
    )

    result.update({
        "projection":
            projection["projection"],

        "firstStockoutDate":
            projection["firstStockoutDate"],

        "firstSafetyBreachDate":
            projection["firstSafetyBreachDate"],

        "minimumProjectedStock":
            projection["minimumProjectedStock"],

        "endingProjectedStock":
            projection["endingProjectedStock"],
    })

    stockout_date = projection[
        "firstStockoutDate"
    ]

    if stockout_date is not None:
        result["daysUntilStockout"] = (
            stockout_date - as_of
        ).days

    # Planning cannot proceed without
    # validated policy.

    if not planning_policy["isValid"]:
        result["flags"] = sorted(flags)

        return result

    if method not in (
        "PURCHASE",
        "PRODUCTION",
    ):
        flags.add(
            "UNKNOWN_PROCUREMENT_METHOD"
        )

        result["flags"] = sorted(flags)

        return result

    if method == "PRODUCTION":
        bom = item.get("bom")

        if not bom or not bom.get("isValid"):
            flags.add(
                "INVALID_PRODUCTION_BOM"
            )

            result["flags"] = sorted(flags)

            return result

    # ==================================================
    # PLANNING PARAMETERS
    # ==================================================

    reorder_point = calculate_reorder_point(
        daily_forecast,
        lead_time_days,
        safety_stock,
    )

    target_stock = calculate_target_stock(
        daily_forecast,
        lead_time_days,
        review_days,
        safety_stock,
    )

    arrival_date = as_of + timedelta(
        days=lead_time_days
    )

    target_date = as_of + timedelta(
        days=lead_time_days
        + review_days - 1
    )

    result.update({
        "reorderPoint": reorder_point,
        "targetStock": target_stock,

        "expectedReplenishmentDate":
            arrival_date,
    })

    projection_index = {
        row["date"]: row

        for row in projection["projection"]
    }

    arrival_row = projection_index[
        arrival_date
    ]

    target_row = projection_index[
        target_date
    ]

    projected_at_arrival = arrival_row[
        "projectedStock"
    ]

    projected_at_target = target_row[
        "projectedStock"
    ]

    result.update({
        "projectedStockAtArrival":
            projected_at_arrival,

        "projectedStockAtTargetDate":
            projected_at_target,
    })

    # ==================================================
    # EXPEDITE EXISTING SUPPLY
    # ==================================================

    if (
        stockout_date is not None
        and stockout_date < arrival_date
    ):
        flags.add(
            "STOCKOUT_BEFORE_REPLENISHMENT"
        )

        for row in supply_schedule["details"]:
            if (
                row["expectedDate"]
                > stockout_date
            ):
                result[
                    "expediteCandidates"
                ].append(row)

        for row in supply_schedule["excluded"]:
            result[
                "expediteCandidates"
            ].append(row)

    # ==================================================
    # REPLENISHMENT REQUIREMENT
    # ==================================================

    protection_rows = [
        row

        for row in projection["projection"]

        if (
            arrival_date
            <= row["date"]
            <= target_date
        )
    ]

    minimum_protection_stock = min(
        (
            row["projectedStock"]
            for row in protection_rows
        ),
        default=projected_at_target,
    )

    raw_required_qty = max(
        0.0,

        safety_stock
        - minimum_protection_stock,
    )

    result["rawRequiredQty"] = (
        raw_required_qty
    )

    # Forecast quality and reconciliation
    # issues must be reviewed before generating
    # a final purchase/production suggestion.

    blocking_flags = {
        "NEGATIVE_COMMITTED",
        "NEGATIVE_STOCK",
        "COMMITTED_MISMATCH",
        "INCOMING_MISMATCH",
        "UNRESOLVED_COMMITMENT",
        "INVALID_PRODUCTION_BOM",
        "PRODUCTION_SUPPLY_REVIEW",
        "PRODUCTION_COMMITMENT_REVIEW",
        "OVERDUE_PURCHASE_ORDER",
        "UNKNOWN_PURCHASE_ETA",
        "UNRELEASED_PRODUCTION",
    }

    if forecast.get("quality") == "REVIEW_REQUIRED":
        flags.add(
            "FORECAST_REVIEW_REQUIRED"
        )

        blocking_flags.add(
            "FORECAST_REVIEW_REQUIRED"
        )

    if (
        method == "PURCHASE"
        and not item.get("preferredVendor")
    ):
        flags.add(
            "MISSING_PREFERRED_VENDOR"
        )

        blocking_flags.add(
            "MISSING_PREFERRED_VENDOR"
        )

    if flags.intersection(blocking_flags):
        result["action"] = "REVIEW_REQUIRED"

        result["priority"] = (
            "CRITICAL"
            if stockout_date is not None
            and stockout_date <= arrival_date
            else "REVIEW"
        )

        result["flags"] = sorted(flags)

        return result

    # ==================================================
    # FINAL QUANTITY
    # ==================================================

    suggested_qty = calculate_order_quantity(
        required_qty=raw_required_qty,

        min_order_qty=(planning_policy["minOrderQty"]
                       if method == "PRODUCTION" else 0.0),

        order_multiple=planning_policy[
            "orderMultiple"
        ],
    )

    result["suggestedQty"] = suggested_qty

    result["suggestedPurchaseQty"] = 0.0
    result["suggestedProductionQty"] = 0.0

    # ==================================================
    # ACTION AND PRIORITY
    # ==================================================

    if (
        stockout_date is not None
        and stockout_date < arrival_date
    ):
        result["priority"] = "CRITICAL"

    elif (
        stockout_date is not None
        and stockout_date <= target_date
    ):
        result["priority"] = "HIGH"

    elif suggested_qty > 0:
        result["priority"] = "MEDIUM"

    else:
        result["priority"] = "LOW"

    if suggested_qty > 0:

        if method == "PURCHASE":
            result["action"] = "PURCHASE"

            result["suggestedPurchaseQty"] = (
                suggested_qty
            )

            unit_cost = _number(
                item.get("unitCost")
            )

            if unit_cost > 0:
                result[
                    "estimatedPurchaseValue"
                ] = (
                    suggested_qty * unit_cost
                )

        elif method == "PRODUCTION":
            result["action"] = "PRODUCE"

            result["suggestedProductionQty"] = (
                suggested_qty
            )

    elif result["expediteCandidates"]:
        result["action"] = "EXPEDITE"

    elif (
        stockout_date is not None
        and stockout_date <= target_date
    ):
        result["action"] = "REVIEW_REQUIRED"

    elif (
        daily_forecast == 0
        and demand_schedule[
            "unresolvedCommitted"
        ] == 0
        and not demand_schedule["sales"]
        and not demand_schedule["production"]
    ):
        result["action"] = "NO_DEMAND"

    else:
        result["action"] = "MONITOR"

    if result["expediteCandidates"]:
        flags.add(
            "EXPEDITE_EXISTING_SUPPLY"
        )

    result["flags"] = sorted(flags)

    return result


# ==================================================
# MULTIPLE ITEM PLANNING
# ==================================================

def analyze_replenishment_plans(
    items,
    policies=None,
    as_of=None,
    horizon_days=PLANNING_HORIZON_DAYS,
):
    policies = policies or {}

    as_of = _to_date(
        as_of or date.today()
    )

    results = {}

    for item in items:
        item_code = item["itemCode"]

        results[item_code] = analyze_planning(
            item=item,

            policy=policies.get(
                item_code,
                {},
            ),

            as_of=as_of,

            horizon_days=horizon_days,
        )

    return results