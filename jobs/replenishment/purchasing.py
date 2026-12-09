import math

from collections import defaultdict
from datetime import date, datetime, timedelta

from .config import WAREHOUSE_CODE, PLANNING_HORIZON_DAYS

from .materials import project_material_stock

from .planning import resolve_policy


EPSILON = 0.000001


BLOCKING_FLAGS = {
    "NEGATIVE_STOCK",
    "NEGATIVE_COMMITTED",
    "COMMITTED_MISMATCH",
    "INCOMING_MISMATCH",
    "UNRESOLVED_COMMITMENT",
    "UNRESOLVED_MATERIAL_COMMITMENT",
    "UNRESOLVED_MATERIAL_SUPPLY",
    "PRODUCTION_SUPPLY_REVIEW",
    "PRODUCTION_COMMITMENT_REVIEW",
    "OVERDUE_PURCHASE_ORDER",
    "UNKNOWN_PURCHASE_ETA",
    "FORECAST_REVIEW_REQUIRED",
    "MISSING_FORECAST",
    "INVALID_FORECAST",
    "MATERIAL_FORECAST_REVIEW_REQUIRED",
    "MISSING_MATERIAL_FORECAST",
    "INVALID_MATERIAL_FORECAST",
    "UNKNOWN_FORECAST_COMPOSITION",
}


# ==================================================
# HELPERS
# ==================================================

def _number(value):
    if value is None:
        return 0.0

    result = float(value)

    if not math.isfinite(result):
        raise ValueError("Invalid numeric value")

    return result


def _to_date(value):
    if value is None:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    return date.fromisoformat(str(value)[:10])


def _round_qty(value):
    return round(value, 6)


def _item_key(item):
    return (
        item["itemCode"],
        item.get("warehouse", WAREHOUSE_CODE),
    )


def _ceil_multiple(quantity, multiple):
    if multiple <= 0:
        raise ValueError("Invalid order multiple")

    return (
        math.ceil(quantity / multiple)
        * multiple
    )


# ==================================================
# PURCHASE ITEM INDEX
# ==================================================

def build_purchase_item_index(
    items,
    material_items=None,
):
    index = {}

    for item in material_items or []:
        index[_item_key(item)] = item

    for item in items:
        index[_item_key(item)] = item

    return index


# ==================================================
# MATERIAL REQUIREMENT INDEX
# ==================================================

def build_material_requirement_index(
    material_availability,
):
    index = {}

    if not material_availability:
        return index

    for material in material_availability.get(
        "materials",
        [],
    ):
        index[_item_key(material)] = material

    return index


# ==================================================
# PRODUCTION DEMAND SCHEDULE
# ==================================================

def build_dependent_demand_schedule(
    material_requirement,
    as_of,
):
    schedule = defaultdict(float)

    if not material_requirement:
        return {}

    for source in material_requirement.get(
        "sources",
        [],
    ):
        required_date = _to_date(
            source.get("requiredDate")
        )

        if required_date is None:
            continue

        required_date = max(
            as_of,
            required_date,
        )

        quantity = _number(
            source.get("requiredQty")
        )

        if quantity <= 0:
            continue

        schedule[required_date] += quantity

    return dict(schedule)


# ==================================================
# PURCHASE POLICY
# ==================================================

def resolve_purchase_policy(
    item,
    policy=None,
):
    resolved = resolve_policy(
        item,
        policy or {},
    )

    flags = set(
        resolved.get("flags", [])
    )

    purchase_pack = _number(
        item.get("purchasePack")
    )

    if purchase_pack <= 0:
        flags.add("INVALID_PURCHASE_PACK")

    order_multiple = resolved.get(
        "orderMultiple"
    )

    # Policy quantity is expressed in inventory UoM.
    # Do not automatically assume purchasePack
    # is the supplier's minimum order multiple.

    if (
        order_multiple is not None
        and _number(order_multiple) <= 0
    ):
        flags.add("INVALID_ORDER_MULTIPLE")

    resolved.update({
        "purchasePack": purchase_pack,

        "quantityUom": "INVENTORY_UOM",

        "flags": sorted(flags),

        "isValid": (
            resolved.get("isValid", False)
            and not flags
        ),
    })

    return resolved


# ==================================================
# PURCHASE QUANTITY
# ==================================================

def calculate_purchase_quantity(
    required_qty,
    min_order_qty,
    order_multiple,
):
    required_qty = max(
        0.0,
        _number(required_qty),
    )

    if required_qty <= EPSILON:
        return 0.0

    order_multiple = _number(
        order_multiple
    )

    if order_multiple <= 0:
        raise ValueError("Invalid order multiple")

    quantity = required_qty

    return _ceil_multiple(
        quantity,
        order_multiple,
    )


# ==================================================
# PURCHASE UOM CONVERSION
# ==================================================

def convert_purchase_quantity(
    inventory_qty,
    purchase_pack,
):
    inventory_qty = _number(
        inventory_qty
    )

    purchase_pack = _number(
        purchase_pack
    )

    if purchase_pack <= 0:
        return None

    return _round_qty(
        inventory_qty / purchase_pack
    )


# ==================================================
# PURCHASE PROJECTION
# ==================================================

def build_purchase_projection(
    item,
    dependent_demand,
    as_of,
    horizon_days,
    is_material=False,
):
    if not 1 <= horizon_days <= 365:
        raise ValueError(
            "horizon_days must be between 1 and 365"
        )

    end_date = as_of + timedelta(
        days=horizon_days - 1
    )

    return project_material_stock(
        item=item,

        as_of=as_of,

        required_date=end_date,

        allocations=dependent_demand,
        is_material=is_material,
    )


# ==================================================
# REPLENISHMENT QUANTITY
# ==================================================

def calculate_required_purchase(
    projection,
    arrival_date,
    target_date,
    safety_stock,
):
    rows = projection.get(
        "projection",
        [],
    )

    relevant_rows = [
        row

        for row in rows

        if (
            arrival_date
            <= _to_date(row["date"])
            <= target_date
        )
    ]

    if not relevant_rows:
        return None

    minimum_projected_stock = min(
        _number(row["projectedStock"])

        for row in relevant_rows
    )

    required_qty = max(
        0.0,

        safety_stock
        - minimum_projected_stock,
    )

    return required_qty


# ==================================================
# STOCKOUT ANALYSIS
# ==================================================

def find_first_stockout(projection):
    for row in projection.get(
        "projection",
        [],
    ):
        if _number(row["projectedStock"]) <= 0:
            return _to_date(
                row["date"]
            )

    return None


def calculate_purchase_priority(
    first_stockout_date,
    arrival_date,
    target_date,
    required_qty,
):
    if first_stockout_date is not None:
        if first_stockout_date < arrival_date:
            return "CRITICAL"

        if first_stockout_date <= target_date:
            return "HIGH"

    if (
        required_qty is not None
        and required_qty > EPSILON
    ):
        return "MEDIUM"

    return "LOW"


# ==================================================
# POST PURCHASE PROJECTION
# ==================================================

def simulate_purchase_receipt(
    projection,
    arrival_date,
    purchase_qty,
):
    purchase_qty = _number(
        purchase_qty
    )

    result = []

    for source in projection.get(
        "projection",
        [],
    ):
        row = dict(source)

        current_date = _to_date(
            row["date"]
        )

        opening_adjustment = (
            purchase_qty

            if current_date > arrival_date

            else 0.0
        )

        suggested_incoming = (
            purchase_qty

            if current_date == arrival_date

            else 0.0
        )

        closing_adjustment = (
            purchase_qty

            if current_date >= arrival_date

            else 0.0
        )

        projected_stock = (
            _number(row["projectedStock"])
            + closing_adjustment
        )

        row.update({
            "openingStock": _round_qty(
                _number(row["openingStock"])
                + opening_adjustment
            ),

            "existingIncoming": _number(
                row.get("incoming")
            ),

            "suggestedIncoming": _round_qty(
                suggested_incoming
            ),

            "incoming": _round_qty(
                _number(row.get("incoming"))
                + suggested_incoming
            ),

            "projectedStock": _round_qty(
                projected_stock
            ),

            "shortageQty": _round_qty(
                max(0.0, -projected_stock)
            ),
        })

        # This field belongs to material allocation.
        # It is not recalculated by purchase simulation.

        row.pop(
            "availableForProduction",
            None,
        )

        result.append(row)

    return result


# ==================================================
# EXPEDITE EXISTING PURCHASE ORDERS
# ==================================================

def find_expedite_candidates(
    item,
    first_stockout_date,
):
    if first_stockout_date is None:
        return []

    candidates = []

    for row in item.get(
        "purchaseOrders",
        [],
    ):
        quantity = _number(
            row.get("IncomingQty")
        )

        if quantity <= 0:
            continue

        expected_date = _to_date(
            row.get("ExpectedDate")
        )

        arrival_status = row.get(
            "ArrivalStatus"
        )

        if (
            expected_date is None

            or expected_date > first_stockout_date

            or arrival_status == "OVERDUE"
        ):
            candidates.append({
                "docEntry": row.get("DocEntry"),

                "docNum": row.get("DocNum"),

                "lineNum": row.get("LineNum"),

                "supplierCode": row.get(
                    "SupplierCode"
                ),

                "supplierName": row.get(
                    "SupplierName"
                ),

                "expectedDate": expected_date,

                "requiredBefore": first_stockout_date,

                "incomingQty": quantity,

                "arrivalStatus": arrival_status,
            })

    return candidates


# ==================================================
# SINGLE ITEM PURCHASE ANALYSIS
# ==================================================

def analyze_purchase_item(
    item,
    as_of,
    policy=None,
    material_requirement=None,
    horizon_days=PLANNING_HORIZON_DAYS,
):
    as_of = _to_date(as_of)

    if as_of is None:
        raise ValueError("as_of is required")

    stock = item.get("stock") or {}

    demand = item.get("demand") or {}

    forecast = demand.get("forecast") or {}

    procurement = item.get(
        "procurement"
    ) or {}

    procurement_method = procurement.get(
        "effectiveProcurementMethod"
    )

    daily_forecast = forecast.get(
        "dailyForecast"
    )

    dependent_demand = (
        build_dependent_demand_schedule(
            material_requirement,
            as_of,
        )
    )

    resolved_policy = resolve_purchase_policy(
        item,
        policy,
    )

    flags = set(
        resolved_policy.get("flags", [])
    )

    flags.update(
        item.get("flags", [])
    )

    material_required_qty = sum(
        dependent_demand.values()
    )

    material_allocated_qty = _number(
        (material_requirement or {}).get(
            "allocatedQty"
        )
    )

    result = {
        "itemCode": item["itemCode"],

        "itemName": item["itemName"],

        "warehouse": item.get(
            "warehouse",
            WAREHOUSE_CODE,
        ),

        "procurementMethod": procurement_method,

        "supplierCode": item.get(
            "preferredVendor"
        ),

        "supplierName": None,
        "purchaseHistory": item.get("purchaseHistory"),
        "sapMOQReference": (item.get("master") or {}).get("SAPMinOrderQty"),
        "purchaseReferenceFlags": [],
        "orderMultipleReference": resolved_policy.get("orderMultipleReference"),

        "inventoryUom": item.get(
            "inventoryUom"
        ),

        "purchaseUom": item.get(
            "purchaseUom"
        ),

        "purchasePack": item.get(
            "purchasePack"
        ),

        "unitCost": item.get("unitCost"),

        "onHand": stock.get("onHand"),

        "planningAvailable": stock.get(
            "planningAvailable"
        ),

        "planningIncoming": stock.get(
            "planningIncoming"
        ),

        "dailyForecast": daily_forecast,

        "forecastQuality": forecast.get(
            "quality"
        ),

        "isProductionMaterial": (
            material_requirement is not None
        ),

        "grossMaterialRequiredQty": _round_qty(
            material_required_qty
        ),

        "allocatedMaterialQty": _round_qty(
            material_allocated_qty
        ),

        "netMaterialRequiredQty": (
            (material_requirement or {}).get(
                "netRequiredQty"
            )
        ),

        "dependentDemand": [
            {
                "date": required_date,
                "quantity": _round_qty(quantity),
            }

            for required_date, quantity

            in sorted(dependent_demand.items())
        ],

        "policy": resolved_policy,

        "safetyStock": None,

        "reorderPoint": None,

        "targetStock": None,

        "expectedArrivalDate": None,

        "targetDate": None,

        "firstStockoutDate": None,

        "daysUntilStockout": None,

        "shortageBeforeArrival": None,

        "rawRequiredQty": None,

        "candidatePurchaseQty": None,

        "suggestedPurchaseQty": None,

        "suggestedPurchaseUomQty": None,

        "estimatedPurchaseValue": None,

        "expediteCandidates": [],

        "baselineProjection": [],

        "recommendedProjection": [],

        "firstStockoutAfterPurchase": None,

        "action": "REVIEW_REQUIRED",

        "priority": "REVIEW",

        "purchaseExecutionReady": False,

        "flags": [],
    }

    supplier = item.get("supplier") or {}

    result["supplierName"] = supplier.get(
        "supplierName"
    )

    if procurement_method != "PURCHASE":
        flags.add("NOT_PURCHASE_PROCUREMENT")

        result["flags"] = sorted(flags)

        return result

    prefix = "MATERIAL_" if result["isProductionMaterial"] else ""
    if daily_forecast is None:
        flags.add("MISSING_" + prefix + "FORECAST")

        result["flags"] = sorted(flags)

        return result

    daily_forecast = _number(
        daily_forecast
    )

    if daily_forecast < 0:
        flags.add("INVALID_" + prefix + "FORECAST")

        result["flags"] = sorted(flags)

        return result

    if not result["supplierCode"]:
        flags.add("MISSING_PREFERRED_VENDOR")

    if forecast.get("quality") == "REVIEW_REQUIRED":
        flags.add(
            prefix + "FORECAST_REVIEW_REQUIRED"
        )

    lead_time = resolved_policy.get(
        "leadTimeDays"
    )

    review_days = resolved_policy.get(
        "reviewDays"
    )

    safety_days = resolved_policy.get(
        "safetyDays"
    )

    projection_days = horizon_days

    if lead_time is not None:
        projection_days = max(
            projection_days,
            int(lead_time) + 1,
        )

    if (
        lead_time is not None
        and review_days is not None
    ):
        projection_days = max(
            projection_days,

            int(lead_time)
            + int(review_days),
        )

    if dependent_demand:
        last_required_date = max(
            dependent_demand
        )

        projection_days = max(
            projection_days,

            (
                last_required_date
                - as_of
            ).days + 1,
        )

    if projection_days > 365:
        flags.add(
            "PURCHASE_HORIZON_EXCEEDS_LIMIT"
        )

        result["flags"] = sorted(flags)

        return result

    projection = build_purchase_projection(
        item=item,

        dependent_demand=dependent_demand,

        as_of=as_of,

        horizon_days=projection_days,
        is_material=result["isProductionMaterial"],
    )

    flags.update(
        projection.get("flags", [])
    )

    rows = projection.get(
        "projection",
        [],
    )

    result["baselineProjection"] = rows

    if not rows:
        flags.add("PURCHASE_PROJECTION_UNAVAILABLE")

        result["flags"] = sorted(flags)

        return result

    first_stockout_date = find_first_stockout(
        projection
    )

    result["firstStockoutDate"] = (
        first_stockout_date
    )

    if first_stockout_date is not None:
        result["daysUntilStockout"] = (
            first_stockout_date - as_of
        ).days

        # Preserve stock urgency even when policy
        # or forecast quality is incomplete.

        if result["daysUntilStockout"] <= 1:
            result["priority"] = "CRITICAL"

        else:
            result["priority"] = "HIGH"

    result["expediteCandidates"] = (
        find_expedite_candidates(
            item,
            first_stockout_date,
        )
    )

    if (
        lead_time is None

        or review_days is None

        or safety_days is None
    ):
        result["flags"] = sorted(flags)

        return result

    lead_time = int(lead_time)

    review_days = int(review_days)

    safety_days = _number(
        safety_days
    )

    arrival_date = as_of + timedelta(
        days=lead_time
    )

    target_date = as_of + timedelta(
        days=lead_time + review_days - 1
    )

    safety_stock = (
        daily_forecast * safety_days
    )

    reorder_point = (
        daily_forecast * lead_time
        + safety_stock
    )

    target_stock = (
        daily_forecast
        * (lead_time + review_days)
        + safety_stock
    )

    result.update({
        "safetyStock": _round_qty(
            safety_stock
        ),

        "reorderPoint": _round_qty(
            reorder_point
        ),

        "targetStock": _round_qty(
            target_stock
        ),

        "expectedArrivalDate": arrival_date,

        "targetDate": target_date,
    })

    before_arrival = [
        row

        for row in rows

        if _to_date(row["date"]) < arrival_date
    ]

    shortage_before_arrival = max(
        [
            _number(row["shortageQty"])

            for row in before_arrival
        ],

        default=0.0,
    )

    result["shortageBeforeArrival"] = (
        _round_qty(shortage_before_arrival)
    )

    if shortage_before_arrival > EPSILON:
        flags.add("SHORTAGE_BEFORE_PURCHASE_ARRIVAL")

    raw_required_qty = calculate_required_purchase(
        projection=projection,

        arrival_date=arrival_date,

        target_date=target_date,

        safety_stock=safety_stock,
    )

    if raw_required_qty is None:
        flags.add("INVALID_PURCHASE_TARGET_WINDOW")

        result["flags"] = sorted(flags)

        return result

    result["rawRequiredQty"] = _round_qty(
        raw_required_qty
    )

    result["priority"] = calculate_purchase_priority(
        first_stockout_date=first_stockout_date,

        arrival_date=arrival_date,

        target_date=target_date,

        required_qty=raw_required_qty,
    )

    if result["expediteCandidates"]:
        flags.add("EXPEDITE_EXISTING_PURCHASE")

    order_multiple = resolved_policy.get(
        "orderMultiple"
    )

    if (
        order_multiple is None

        or _number(order_multiple) <= 0
    ):
        result["flags"] = sorted(flags)

        return result

    purchase_qty = calculate_purchase_quantity(
        required_qty=raw_required_qty,

        min_order_qty=None,

        order_multiple=order_multiple,
    )

    result["candidatePurchaseQty"] = _round_qty(
        purchase_qty
    )

    # Informational only: never change quantity or blocking flags.
    if purchase_qty > EPSILON:
        reference_flags = []
        multiple_reference = resolved_policy.get("orderMultipleReference") or {}
        if multiple_reference.get("reason"):
            reference_flags.append(multiple_reference["reason"])
        history = result.get("purchaseHistory") or {}
        if history.get("sampleCount", 0) < 10:
            reference_flags.append("INSUFFICIENT_PO_HISTORY")
        else:
            if purchase_qty < history["minObservedQty"]:
                reference_flags.append("BELOW_HISTORICAL_MIN")
            elif purchase_qty > history["maxObservedQty"]:
                reference_flags.append("ABOVE_HISTORICAL_MAX")
            else:
                reference_flags.append("WITHIN_HISTORICAL_RANGE")
        if _number(result.get("sapMOQReference")) > purchase_qty:
            reference_flags.append("BELOW_SAP_MOQ")
        result["purchaseReferenceFlags"] = reference_flags

    # Candidate quantity remains visible even when
    # the final recommendation requires review.

    blocking = (
        flags.intersection(BLOCKING_FLAGS)
    )

    if (
        not resolved_policy.get("isValid")

        or blocking

        or not result["supplierCode"]
    ):
        result["flags"] = sorted(flags)

        return result

    purchase_uom_qty = convert_purchase_quantity(
        inventory_qty=purchase_qty,

        purchase_pack=resolved_policy[
            "purchasePack"
        ],
    )

    result.update({
        "suggestedPurchaseQty": _round_qty(
            purchase_qty
        ),

        "suggestedPurchaseUomQty": purchase_uom_qty,
    })

    unit_cost = _number(
        item.get("unitCost")
    )

    if purchase_qty > EPSILON:
        result["action"] = "PURCHASE"

        if unit_cost > 0:
            result["estimatedPurchaseValue"] = round(
                purchase_qty * unit_cost,
                2,
            )

        else:
            flags.add("MISSING_UNIT_COST")

    elif result["expediteCandidates"]:
        result["action"] = "EXPEDITE"

    elif shortage_before_arrival > EPSILON:
        result["action"] = "REVIEW_REQUIRED"

    elif (
        daily_forecast == 0

        and material_required_qty == 0

        and _number(
            stock.get("planningCommitted")
        ) == 0
    ):
        result["action"] = "NO_DEMAND"

    else:
        result["action"] = "MONITOR"

    recommended_projection = (
        simulate_purchase_receipt(
            projection=projection,

            arrival_date=arrival_date,

            purchase_qty=purchase_qty,
        )
    )

    result["recommendedProjection"] = (
        recommended_projection
    )

    result["firstStockoutAfterPurchase"] = (
        find_first_stockout({
            "projection": recommended_projection
        })
    )

    result["flags"] = sorted(flags)

    return result


# ==================================================
# SUPPLIER CONSOLIDATION
# ==================================================

def group_purchase_suggestions_by_supplier(
    suggestions,
):
    groups = {}

    priority_order = {
        "CRITICAL": 0,
        "HIGH": 1,
        "MEDIUM": 2,
        "REVIEW": 3,
        "LOW": 4,
    }

    for item in suggestions:
        if item.get("action") != "PURCHASE":
            continue

        quantity = _number(
            item.get("suggestedPurchaseQty")
        )

        if quantity <= EPSILON:
            continue

        supplier_code = item.get(
            "supplierCode"
        )

        if not supplier_code:
            continue

        # Separate warehouse requirements.

        key = (
            supplier_code,
            item["warehouse"],
        )

        if key not in groups:
            groups[key] = {
                "supplierCode": supplier_code,

                "supplierName": item.get(
                    "supplierName"
                ),

                "warehouse": item["warehouse"],

                "totalItems": 0,

                "estimatedPurchaseValue": 0.0,

                "itemsWithoutCost": 0,

                "priority": "LOW",

                "earliestRequiredArrival": None,

                "items": [],
                "purchaseExecutionReady": False,
            }

        group = groups[key]

        group["totalItems"] += 1

        estimated_value = item.get(
            "estimatedPurchaseValue"
        )

        if estimated_value is None:
            group["itemsWithoutCost"] += 1

        else:
            group["estimatedPurchaseValue"] += (
                estimated_value
            )

        priority = item.get(
            "priority",
            "LOW",
        )

        if (
            priority_order.get(priority, 99)

            < priority_order.get(
                group["priority"],
                99,
            )
        ):
            group["priority"] = priority

        expected_arrival = item.get(
            "expectedArrivalDate"
        )

        if expected_arrival is not None:
            if (
                group["earliestRequiredArrival"]
                is None
            ):
                group["earliestRequiredArrival"] = (
                    expected_arrival
                )

            else:
                group["earliestRequiredArrival"] = min(
                    group["earliestRequiredArrival"],
                    expected_arrival,
                )

        group["items"].append({
            "itemCode": item["itemCode"],

            "itemName": item["itemName"],

            "inventoryUom": item["inventoryUom"],

            "purchaseUom": item["purchaseUom"],

            "purchasePack": item["purchasePack"],

            "inventoryQty": quantity,

            "purchaseQty": item[
                "suggestedPurchaseUomQty"
            ],

            "expectedArrivalDate": expected_arrival,

            "estimatedPurchaseValue": estimated_value,

            "priority": priority,

            "isProductionMaterial": item[
                "isProductionMaterial"
            ],
            "flags": item.get("flags", []),
            "purchaseReferenceFlags": item.get("purchaseReferenceFlags", []),
            "shortageBeforeArrival": item.get("shortageBeforeArrival"),
        })

    results = list(groups.values())

    for group in results:
        group["estimatedPurchaseValue"] = round(
            group["estimatedPurchaseValue"],
            2,
        )

        group["estimatedValueComplete"] = (
            group["itemsWithoutCost"] == 0
        )

        group["items"].sort(
            key=lambda item: (
                priority_order.get(
                    item["priority"],
                    99,
                ),

                item["itemCode"],
            )
        )

    return sorted(
        results,

        key=lambda group: (
            priority_order.get(
                group["priority"],
                99,
            ),

            group["supplierCode"],

            group["warehouse"],
        ),
    )


# ==================================================
# PURCHASE SUMMARY
# ==================================================

def build_purchase_summary(
    suggestions,
    supplier_groups,
):
    summary = {
        "totalItems": len(suggestions),

        "purchaseItems": 0,

        "expediteItems": 0,

        "monitorItems": 0,

        "reviewItems": 0,

        "noDemandItems": 0,

        "criticalItems": 0,

        "highPriorityItems": 0,

        "mediumPriorityItems": 0,

        "productionMaterialItems": 0,

        "productionMaterialPurchaseItems": 0,

        "shortageBeforeArrivalItems": 0,

        "purchaseItemsWithoutCost": 0,

        "totalSuppliers": len({
            group["supplierCode"]

            for group in supplier_groups
        }),

        "totalSupplierGroups": len(
            supplier_groups
        ),

        "estimatedPurchaseValue": 0.0,
    }

    action_fields = {
        "PURCHASE": "purchaseItems",

        "EXPEDITE": "expediteItems",

        "MONITOR": "monitorItems",

        "REVIEW_REQUIRED": "reviewItems",

        "NO_DEMAND": "noDemandItems",
    }

    priority_fields = {
        "CRITICAL": "criticalItems",

        "HIGH": "highPriorityItems",

        "MEDIUM": "mediumPriorityItems",
    }

    for item in suggestions:
        action = item.get(
            "action",
            "REVIEW_REQUIRED",
        )

        action_field = action_fields.get(
            action,
            "reviewItems",
        )

        summary[action_field] += 1

        priority_field = priority_fields.get(
            item.get("priority")
        )

        if priority_field:
            summary[priority_field] += 1

        if item.get("isProductionMaterial"):
            summary["productionMaterialItems"] += 1

            if action == "PURCHASE":
                summary[
                    "productionMaterialPurchaseItems"
                ] += 1

        if _number(
            item.get("shortageBeforeArrival")
        ) > EPSILON:
            summary[
                "shortageBeforeArrivalItems"
            ] += 1

        if action == "PURCHASE":
            value = item.get(
                "estimatedPurchaseValue"
            )

            if value is None:
                summary[
                    "purchaseItemsWithoutCost"
                ] += 1

            else:
                summary[
                    "estimatedPurchaseValue"
                ] += value

    summary["estimatedPurchaseValue"] = round(
        summary["estimatedPurchaseValue"],
        2,
    )

    grouped_count = sum(g["totalItems"] for g in supplier_groups)
    grouped_value = round(sum(g["estimatedPurchaseValue"] for g in supplier_groups), 2)
    summary["consolidationConsistent"] = (
        grouped_count == summary["purchaseItems"]
        and abs(grouped_value - summary["estimatedPurchaseValue"]) < 0.011
        and sum(g["itemsWithoutCost"] for g in supplier_groups) == summary["purchaseItemsWithoutCost"]
    )
    summary["purchaseExecutionReady"] = False
    return summary


# ==================================================
# SORT PURCHASE SUGGESTIONS
# ==================================================

def sort_purchase_suggestions(suggestions):
    priority_order = {
        "CRITICAL": 0,
        "HIGH": 1,
        "MEDIUM": 2,
        "REVIEW": 3,
        "LOW": 4,
    }

    def sort_key(item):
        days = item.get(
            "daysUntilStockout"
        )

        return (
            priority_order.get(
                item.get("priority"),
                99,
            ),

            days if days is not None else float("inf"),

            item["itemCode"],

            item["warehouse"],
        )

    return sorted(
        suggestions,
        key=sort_key,
    )


# ==================================================
# MAIN PURCHASE PLANNING SERVICE
# ==================================================

def analyze_purchase_suggestions(
    items,
    as_of,
    material_items=None,
    material_availability=None,
    policies=None,
    horizon_days=PLANNING_HORIZON_DAYS,
):
    as_of = _to_date(as_of)

    if as_of is None:
        raise ValueError("as_of is required")

    if not 1 <= horizon_days <= 365:
        raise ValueError(
            "horizon_days must be between 1 and 365"
        )

    policies = policies or {}

    item_index = build_purchase_item_index(
        items=items,

        material_items=material_items,
    )

    material_index = (
        build_material_requirement_index(
            material_availability
        )
    )

    selected_keys = {
        _item_key(item)

        for item in items
    }

    candidate_keys = (
        selected_keys
        | set(material_index.keys())
    )

    suggestions = []

    missing_material_items = []

    non_purchase_material_items = []

    for key in sorted(candidate_keys):
        item = item_index.get(key)

        material_requirement = (
            material_index.get(key)
        )

        if item is None:
            if material_requirement is not None:
                missing_material_items.append({
                    "itemCode": key[0],

                    "warehouse": key[1],

                    "reason": "MATERIAL_DATA_NOT_LOADED",
                })

            continue

        procurement = item.get(
            "procurement"
        ) or {}

        method = procurement.get(
            "effectiveProcurementMethod"
        )

        if method != "PURCHASE":
            if material_requirement is not None:
                non_purchase_material_items.append({
                    "itemCode": key[0],

                    "warehouse": key[1],

                    "procurementMethod": method,

                    "reason": (
                        "MATERIAL_REQUIRES_PROCUREMENT_REVIEW"
                    ),
                })

            continue

        analysis = analyze_purchase_item(
            item=item,

            as_of=as_of,

            policy=policies.get(
                item["itemCode"]
            ),

            material_requirement=material_requirement,

            horizon_days=horizon_days,
        )

        suggestions.append(analysis)

    suggestions = sort_purchase_suggestions(
        suggestions
    )

    supplier_groups = (
        group_purchase_suggestions_by_supplier(
            suggestions
        )
    )

    summary = build_purchase_summary(
        suggestions,

        supplier_groups,
    )

    if (
        summary["reviewItems"] > 0

        or missing_material_items

        or non_purchase_material_items
    ):
        status = "REVIEW_REQUIRED"

    elif summary["purchaseItems"] > 0:
        status = "PURCHASE_REQUIRED"

    elif summary["expediteItems"] > 0:
        status = "EXPEDITE_REQUIRED"

    elif not suggestions:
        status = "NO_PURCHASE_ITEMS"

    else:
        status = "NO_PURCHASE_REQUIRED"

    return {
        "asOf": as_of,

        "status": status,

        "planningScope": (
            "SELECTED_ITEMS_AND_PRODUCTION_MATERIALS"
        ),

        "demandMethod": (
            "SEPARATE_SALES_AND_PRODUCTION_FORECAST_CONSUMPTION"
        ),

        "quantityBasis": "INVENTORY_UOM",

        "valuationBasis": "INVENTORY_UNIT_COST",

        "productionDemandScenario": (
            "ALL_REQUESTED_PRODUCTION_PLANS"
        ),

        "summary": summary,

        "supplierGroups": supplier_groups,

        "missingMaterialItems": missing_material_items,

        "nonPurchaseMaterialItems": (
            non_purchase_material_items
        ),

        "items": suggestions,
    }