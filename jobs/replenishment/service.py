from collections import defaultdict
from datetime import date, datetime, timedelta

from .config import (
    WAREHOUSE_CODE,
    DEMAND_HISTORY_DAYS,
    PLANNING_HORIZON_DAYS,
)

from .repository import (
    fetch_items,
    fetch_demand,
    fetch_open_purchase_orders,
    fetch_purchase_quantity_history,
    fetch_purchase_order_history,
    fetch_supplier_order_dates,
    fetch_open_sales_orders,
    fetch_open_production_orders,
    fetch_production_commitments,
    fetch_procurement_history,
    fetch_supplier_lead_times,
    fetch_lead_time_completion_rows,
    fetch_bom,
)

from .demand import analyze_demand, build_daily_series
from .safety_stock import calibrate
from .config import (FORECAST_AUTO_SAFETY_ITEM_CODES, SAFETY_SERVICE_LEVEL,
                     ALLOW_LEGACY_SAFETY_UPLIFT, LEGACY_SAFETY_POLICY_NOTES,
                     ALLOW_LEGACY_REVIEW_REDUCTION, SAFETY_EXTENDED_HISTORY_DAYS,
                     EXTENDED_SAFETY_ENABLED, EXTENDED_SAFETY_MAX_DEMAND_CHANGE)
from .planning import resolve_policy
from .purchase_history import analyze_purchase_quantities
from .review_period import analyze_cycles

from .supplier import analyze_supplier_lead_times
from .lead_time import build_references, attach_reference

from .production import (
    analyze_procurement,
    analyze_open_production,
    analyze_production_commitments,
    build_bom_index,
    aggregate_material_requirements,
)

from .planning import analyze_replenishment_plans
from .materials import analyze_material_availability
from .purchasing import analyze_purchase_suggestions


# ==================================================
# HELPERS
# ==================================================

def _number(value):
    return float(value) if value is not None else 0.0


def _normalize_item_codes(item_codes):
    if not isinstance(item_codes, (list, tuple)):
        raise ValueError(
            "item_codes must be a list or tuple"
        )

    codes = tuple(
        dict.fromkeys(
            code.strip()
            for code in item_codes
            if isinstance(code, str)
            and code.strip()
        )
    )

    if not codes:
        raise ValueError(
            "item_codes cannot be empty"
        )

    return codes


def _group_by_item(rows):
    grouped = defaultdict(list)

    for row in rows:
        grouped[row["ItemCode"]].append(row)

    return grouped


def _get_database_date(conn):
    cursor = conn.cursor()

    try:
        cursor.execute(
            "SELECT CAST(GETDATE() AS DATE)"
        )

        value = cursor.fetchone()[0]

        if isinstance(value, datetime):
            return value.date()

        if isinstance(value, date):
            return value

        return date.fromisoformat(str(value)[:10])

    finally:
        cursor.close()


# ==================================================
# LOAD REPLENISHMENT DATA
# ==================================================

def load_replenishment_data(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
    supplier_cycles=None,
):
    codes = _normalize_item_codes(item_codes)

    items = fetch_items(
        conn,
        codes,
        warehouse,
    )

    found_codes = tuple(
        item["ItemCode"]
        for item in items
    )

    found_set = set(found_codes)

    missing_codes = [
        code
        for code in codes
        if code not in found_set
    ]

    result = {
        "requestedItemCodes": list(codes),
        "foundItemCodes": list(found_codes),
        "missingItemCodes": missing_codes,

        "items": items,
        "demand": [],
        "purchaseOrders": [],
        "purchaseQuantityHistory": [],
        "salesOrders": [],
        "productionOrders": [],
        "productionCommitments": [],
        "procurementHistory": [],
        "supplierLeadTimes": [],
        "bom": [],
    }

    if not found_codes:
        return result

    result["demand"] = fetch_demand(
        conn,
        found_codes,
        warehouse,
        DEMAND_HISTORY_DAYS,
    )

    result["itemPurchaseCycles"] = analyze_cycles(fetch_purchase_order_history(conn, found_codes, warehouse), by_item=True)
    result["supplierOrderCycles"] = supplier_cycles if supplier_cycles is not None else analyze_cycles(fetch_supplier_order_dates(conn, warehouse))

    result["purchaseQuantityHistory"] = fetch_purchase_quantity_history(
        conn, found_codes, warehouse, DEMAND_HISTORY_DAYS
    )

    result["purchaseOrders"] = (
        fetch_open_purchase_orders(
            conn,
            found_codes,
            warehouse,
        )
    )

    result["salesOrders"] = (
        fetch_open_sales_orders(
            conn,
            found_codes,
            warehouse,
        )
    )

    result["productionOrders"] = (
        fetch_open_production_orders(
            conn,
            found_codes,
            warehouse,
        )
    )

    result["productionCommitments"] = (
        fetch_production_commitments(
            conn,
            found_codes,
            warehouse,
        )
    )

    result["procurementHistory"] = (
        fetch_procurement_history(
            conn,
            found_codes,
            warehouse,
            DEMAND_HISTORY_DAYS,
        )
    )

    result["supplierLeadTimes"] = (
        fetch_supplier_lead_times(
            conn,
            found_codes,
            warehouse,
            DEMAND_HISTORY_DAYS,
        )
    )

    result["leadTimeReferences"] = build_references(fetch_lead_time_completion_rows(conn, found_codes, warehouse))

    result["bom"] = fetch_bom(
        conn,
        found_codes,
        warehouse,
    )

    return result


# ==================================================
# STOCK RECONCILIATION
# ==================================================

def reconcile_stock(
    item,
    sales_orders,
    purchase_orders,
    production_supply,
    production_commitments,
):
    on_hand = _number(
        item.get("OnHand")
    )

    sap_committed = _number(
        item.get("SAPCommitted")
    )

    sap_incoming = _number(
        item.get("SAPIncoming")
    )

    sales_committed = sum(
        _number(row["CommittedQty"])
        for row in sales_orders
    )

    production_committed = _number(
        production_commitments.get(
            "totalProductionCommitted"
        )
    )

    excluded_committed = _number(
        production_commitments.get(
            "excludedCommitted"
        )
    )

    purchase_incoming = sum(
        _number(row["IncomingQty"])
        for row in purchase_orders
    )

    total_production_incoming = _number(
        production_supply.get(
            "totalProductionIncoming"
        )
    )

    eligible_production_incoming = _number(
        production_supply.get(
            "eligibleIncoming"
        )
    )

    verified_committed = (
        sales_committed
        + production_committed
    )

    verified_incoming = (
        purchase_incoming
        + total_production_incoming
    )

    committed_difference = (
        sap_committed
        - verified_committed
    )

    incoming_difference = (
        sap_incoming
        - verified_incoming
    )

    flags = []

    tolerance = 0.0001

    if on_hand < 0:
        flags.append("NEGATIVE_STOCK")

    if sap_committed < 0:
        flags.append("NEGATIVE_COMMITTED")

    if abs(committed_difference) > tolerance:
        flags.append("COMMITTED_MISMATCH")

    if abs(incoming_difference) > tolerance:
        flags.append("INCOMING_MISMATCH")

    # Preserve unresolved commitments.
    # Do not silently increase available stock.

    planning_committed = max(
        0.0,
        verified_committed - excluded_committed,
        sap_committed - excluded_committed,
    )

    eligible_purchase_incoming = sum(
        _number(row["IncomingQty"])

        for row in purchase_orders

        if row.get("ArrivalStatus") in (
            "EXPECTED",
            "DUE_TODAY",
        )
    )

    overdue_purchase_incoming = sum(
        _number(row["IncomingQty"])

        for row in purchase_orders

        if row.get("ArrivalStatus") == "OVERDUE"
    )

    unknown_eta_incoming = sum(
        _number(row["IncomingQty"])

        for row in purchase_orders

        if row.get("ArrivalStatus") == "UNKNOWN_ETA"
    )

    if overdue_purchase_incoming > 0:
        flags.append("OVERDUE_PURCHASE_ORDER")

    if unknown_eta_incoming > 0:
        flags.append("UNKNOWN_PURCHASE_ETA")

    planning_incoming = (
        eligible_purchase_incoming
        + eligible_production_incoming
    )

    planning_available = (
        on_hand - planning_committed
    )

    inventory_position = (
        planning_available
        + planning_incoming
    )

    return {
        "onHand": on_hand,

        "sapCommitted": sap_committed,
        "sapIncoming": sap_incoming,

        "sapAvailable": (
            on_hand - sap_committed
        ),

        "salesCommitted": sales_committed,

        "productionCommitted":
            production_committed,

        "excludedCommitted":
            excluded_committed,

        "verifiedCommitted":
            verified_committed,

        "committedDifference":
            committed_difference,

        "purchaseIncoming":
            purchase_incoming,

        "productionIncoming":
            total_production_incoming,

        "verifiedIncoming":
            verified_incoming,

        "incomingDifference":
            incoming_difference,

        "eligiblePurchaseIncoming":
            eligible_purchase_incoming,

        "eligibleProductionIncoming":
            eligible_production_incoming,

        "overduePurchaseIncoming":
            overdue_purchase_incoming,

        "unknownEtaIncoming":
            unknown_eta_incoming,

        "planningCommitted":
            planning_committed,

        "planningAvailable":
            planning_available,

        "planningIncoming":
            planning_incoming,

        "inventoryPosition":
            inventory_position,

        "flags": flags,
    }


# ==================================================
# STOCK COVERAGE
# ==================================================

def calculate_stock_coverage(
    stock,
    demand,
):
    forecast = (
        demand.get("forecast") or {}
    ).get("dailyForecast")

    result = {
        "dailyForecast": forecast,
        "physicalDaysOfStock": None,
        "availableDaysOfStock": None,
        "inventoryPositionDays": None,
    }

    if forecast is None or forecast <= 0:
        return result

    result.update({
        "physicalDaysOfStock": (
            max(0.0, stock["onHand"])
            / forecast
        ),

        "availableDaysOfStock": (
            max(0.0, stock["planningAvailable"])
            / forecast
        ),

        "inventoryPositionDays": (
            max(0.0, stock["inventoryPosition"])
            / forecast
        ),
    })

    return result


# ==================================================
# ITEM ANALYSIS
# ==================================================

def build_item_analysis(
    item,
    warehouse,
    demand,
    supplier,
    procurement,
    production,
    commitments,
    purchase_orders,
    sales_orders,
    bom,
):
    item_code = item["ItemCode"]

    vendor_code = item.get(
        "PreferredVendor"
    )

    stock = reconcile_stock(
        item=item,
        sales_orders=sales_orders,
        purchase_orders=purchase_orders,
        production_supply=production,
        production_commitments=commitments,
    )

    coverage = calculate_stock_coverage(
        stock,
        demand,
    )

    flags = set()

    for section in (
        demand,
        supplier or {},
        procurement,
        production,
        commitments,
        stock,
        bom or {},
    ):
        flags.update(
            section.get("flags", [])
        )

    method = procurement[
        "effectiveProcurementMethod"
    ]

    if method == "PURCHASE":
        if not vendor_code:
            flags.add(
                "MISSING_PREFERRED_VENDOR"
            )

        elif supplier is None:
            flags.add(
                "MISSING_SUPPLIER_LEAD_TIME"
            )

        elif supplier.get(
            "suggestedLeadTimeDays"
        ) is None:
            flags.add(
                "UNRELIABLE_SUPPLIER_LEAD_TIME"
            )

    if method == "PRODUCTION":
        if not bom or not bom.get("isValid"):
            flags.add(
                "INVALID_PRODUCTION_BOM"
            )

    unit_cost = _number(
        item.get("UnitCost")
    )

    if unit_cost <= 0:
        flags.add("MISSING_UNIT_COST")

    return {
        "itemCode": item_code,
        "itemName": item["ItemName"],

        "warehouse": warehouse,

        "inventoryUom": item.get(
            "InventoryUom"
        ),

        "purchaseUom": item.get(
            "PurchaseUom"
        ),

        "purchasePack": _number(
            item.get("PurchasePack")
        ),

        "unitCost": unit_cost,

        "preferredVendor": vendor_code,

        "master": item,

        "stock": stock,
        "coverage": coverage,
        "demand": demand,
        "supplier": supplier,
        "procurement": procurement,

        "purchaseOrders": purchase_orders,
        "salesOrders": sales_orders,

        "production": production,
        "productionCommitments": commitments,

        "bom": bom,

        "flags": sorted(flags),
    }


# ==================================================
# PRODUCTION MATERIAL REQUIREMENTS
# ==================================================

def build_production_requirements(
    items,
    bom_index,
):
    production_plans = []

    for item in items:
        planning = item.get("planning") or {}

        if planning.get("action") != "PRODUCE":
            continue

        qty = _number(
            planning.get(
                "suggestedProductionQty"
            )
        )

        if qty <= 0:
            continue

        production_plans.append({
            "itemCode": item["itemCode"],
            "productionQty": qty,
        })

    requirements = (
        aggregate_material_requirements(
            production_plans,
            bom_index,
        )
    )

    # Gross requirements only.
    # Do not automatically add these quantities
    # to existing material purchase suggestions.

    requirements["requirementType"] = (
        "GROSS_MATERIAL_REQUIREMENTS"
    )

    requirements["availabilityValidated"] = False

    return requirements


# ==================================================
# SUMMARY
# ==================================================

def build_summary(items):
    summary = {
        "totalItems": len(items),

        "purchaseItems": 0,
        "productionItems": 0,
        "expediteItems": 0,
        "monitorItems": 0,
        "reviewItems": 0,
        "noDemandItems": 0,

        "criticalItems": 0,
        "highPriorityItems": 0,
        "mediumPriorityItems": 0,
        "lowPriorityItems": 0,

        "projectedStockoutItems": 0,

        "committedMismatchItems": 0,
        "incomingMismatchItems": 0,

        "overduePurchaseItems": 0,

        "estimatedPurchaseValue": 0.0,
        "purchaseItemsWithoutCost": 0,
    }

    action_fields = {
        "PURCHASE": "purchaseItems",
        "PRODUCE": "productionItems",
        "EXPEDITE": "expediteItems",
        "MONITOR": "monitorItems",
        "REVIEW_REQUIRED": "reviewItems",
        "NO_DEMAND": "noDemandItems",
    }

    priority_fields = {
        "CRITICAL": "criticalItems",
        "HIGH": "highPriorityItems",
        "MEDIUM": "mediumPriorityItems",
        "LOW": "lowPriorityItems",
    }

    for item in items:
        planning = item.get("planning") or {}

        action = planning.get(
            "action",
            "REVIEW_REQUIRED",
        )

        priority = planning.get("priority")

        flags = set(
            item.get("flags", [])
        )

        flags.update(
            planning.get("flags", [])
        )

        action_field = action_fields.get(
            action,
            "reviewItems",
        )

        summary[action_field] += 1

        priority_field = priority_fields.get(
            priority
        )

        if priority_field:
            summary[priority_field] += 1

        if planning.get("firstStockoutDate"):
            summary[
                "projectedStockoutItems"
            ] += 1

        if "COMMITTED_MISMATCH" in flags:
            summary[
                "committedMismatchItems"
            ] += 1

        if "INCOMING_MISMATCH" in flags:
            summary[
                "incomingMismatchItems"
            ] += 1

        if "OVERDUE_PURCHASE_ORDER" in flags:
            summary[
                "overduePurchaseItems"
            ] += 1

        if action == "PURCHASE":
            estimated_value = planning.get(
                "estimatedPurchaseValue"
            )

            if estimated_value is None:
                summary[
                    "purchaseItemsWithoutCost"
                ] += 1

            else:
                summary[
                    "estimatedPurchaseValue"
                ] += _number(
                    estimated_value
                )

    summary["estimatedPurchaseValue"] = round(
        summary["estimatedPurchaseValue"],
        2,
    )

    return summary


# ==================================================
# SORT RESULT
# ==================================================

def sort_replenishment_items(items):
    priority_order = {
        "CRITICAL": 0,
        "HIGH": 1,
        "MEDIUM": 2,
        "REVIEW": 3,
        "LOW": 4,
    }

    def sort_key(item):
        planning = item.get("planning") or {}

        priority = priority_order.get(
            planning.get("priority"),
            99,
        )

        days_until_stockout = planning.get(
            "daysUntilStockout"
        )

        if days_until_stockout is None:
            days_until_stockout = float("inf")

        return (
            priority,
            days_until_stockout,
            item["itemCode"],
        )

    return sorted(
        items,
        key=sort_key,
    )


# ==================================================
# MAIN REPLENISHMENT SERVICE
# ==================================================

def analyze_loaded_items(data, warehouse, as_of, procurement_overrides,
                         excluded_production_doc_entries):
    codes = data["foundItemCodes"]
    if not codes:
        return [], {}

    # --------------------------------------------------
    # 2. Demand analysis
    # --------------------------------------------------

    demand_index = analyze_demand(
        item_codes=codes,
        rows=data["demand"],
        end_date=as_of,
    )

    # --------------------------------------------------
    # 3. Supplier analysis
    # --------------------------------------------------

    supplier_refs, item_refs = data.get("leadTimeReferences", ({}, {}))
    supplier_index = analyze_supplier_lead_times(
        data["supplierLeadTimes"]
    )

    # --------------------------------------------------
    # 4. Procurement method
    # --------------------------------------------------

    procurement_index = analyze_procurement(
        items=data["items"],

        procurement_rows=data[
            "procurementHistory"
        ],

        overrides=procurement_overrides,
    )

    # --------------------------------------------------
    # 5. Production supply
    # --------------------------------------------------

    production_index = analyze_open_production(
        rows=data["productionOrders"],

        as_of=as_of,

        excluded_doc_entries=(
            excluded_production_doc_entries
        ),
    )

    # --------------------------------------------------
    # 6. Production commitments
    # --------------------------------------------------

    commitment_index = (
        analyze_production_commitments(
            rows=data[
                "productionCommitments"
            ],

            as_of=as_of,

            excluded_doc_entries=(
                excluded_production_doc_entries
            ),
        )
    )

    # --------------------------------------------------
    # 7. Bill of materials
    # --------------------------------------------------

    bom_index = build_bom_index(
        data["bom"],
        warehouse,
    )

    # --------------------------------------------------
    # 8. Group outstanding documents
    # --------------------------------------------------

    purchase_index = _group_by_item(
        data["purchaseOrders"]
    )

    sales_index = _group_by_item(
        data["salesOrders"]
    )

    # --------------------------------------------------
    # 9. Build item analysis
    # --------------------------------------------------

    results = []
    quantity_index = analyze_purchase_quantities(data.get("purchaseQuantityHistory", []))

    for item in data["items"]:
        item_code = item["ItemCode"]

        vendor_code = item.get(
            "PreferredVendor"
        )

        analysis = build_item_analysis(
            item=item,

            warehouse=warehouse,

            demand=demand_index[item_code],

            supplier=attach_reference(supplier_index.get(vendor_code), vendor_code,
                supplier_refs.get(vendor_code), item_refs.get((item_code, vendor_code))),

            procurement=procurement_index[
                item_code
            ],

            production=production_index.get(
                item_code,
                {},
            ),

            commitments=commitment_index.get(
                item_code,
                {},
            ),

            purchase_orders=purchase_index.get(
                item_code,
                [],
            ),

            sales_orders=sales_index.get(
                item_code,
                [],
            ),

            bom=bom_index.get(item_code),
        )

        analysis["itemPurchaseCycle"] = data.get("itemPurchaseCycles", {}).get((item_code, vendor_code))
        analysis["supplierOrderCycle"] = data.get("supplierOrderCycles", {}).get(vendor_code)
        analysis["purchaseHistory"] = quantity_index.get((item_code, vendor_code))
        results.append(analysis)

    return results, bom_index


def evaluate_extended_stability(values, history_days):
    # Require almost a full prior year of observed history; do not pad before first demand.
    recent = sum(values[-365:])
    previous = sum(values[:-365])
    change = (recent - previous) / previous if previous > 0 else None
    return {"recentDemand365": recent, "previousDemand365": previous,
            "demandChangePercent": round(change * 100, 4) if change is not None else None,
            "demandStabilityPassed": bool(history_days >= 720 and len(values) == history_days
                and change is not None and abs(change) <= EXTENDED_SAFETY_MAX_DEMAND_CHANGE)}


def align_forecast_safety(items, rows, policies, as_of, conn=None, warehouse=WAREHOUSE_CODE):
    """Preserve stored safety unless explicitly approved; fill missing at runtime."""
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["ItemCode"]].append(row)
    for item in items:
        code = item["itemCode"]
        forecast = (item.get("demand") or {}).get("forecast") or {}
        method = forecast.get("method")
        changed = method in ("CROSTON_SBA", "TSB", "SES")
        if (item.get("procurement") or {}).get("effectiveProcurementMethod") != "PURCHASE":
            if changed:
                forecast["quality"] = "REVIEW_REQUIRED"
            continue
        policy = dict(policies.get(code) or {})
        stored = policy.get("safetyDays")
        if not changed and stored is not None and not ((item.get("supplier") or {}).get("runtimeLeadTimeApproved") and policy.get("leadTimeDays") is None):
            continue
        if method not in ("CROSTON_SBA", "TSB", "SES", "HISTORICAL_MEAN", "WEIGHTED_MOVING_AVERAGE"):
            continue
        resolved = resolve_policy(item, policy)
        supplier = item.get("supplier") or {}
        reference = {"quality": "REVIEW_REQUIRED", "reason": "FORECAST_OR_SUPPLIER_NOT_READY"}
        if (forecast.get("quality") == "PROVISIONAL"
                and (supplier.get("dataQuality") == "SUFFICIENT_DATA" or supplier.get("runtimeLeadTimeApproved"))
                and supplier.get("supplierCode") == item.get("preferredVendor")
                and grouped.get(code)):
            values = [float(r["total"]) for r in build_daily_series(grouped[code], as_of)]
            reference = calibrate(values, method, forecast.get("dailyForecast"),
                                  resolved.get("leadTimeDays"), resolved.get("reviewDays"))
        # Only revisit legacy review periods when the original horizon lacks history.
        review_update = None
        if reference.get("reason") == "INSUFFICIENT_BACKTEST_HISTORY":
            rr = resolved.get("reviewDaysReference") or {}
            candidate = rr.get("candidate")
            cycle = item.get("supplierOrderCycle") or {}
            history = item.get("itemPurchaseCycle") or {}
            old_review = policy.get("reviewDays")
            if (ALLOW_LEGACY_REVIEW_REDUCTION
                    and policy.get("policyNotes") in LEGACY_SAFETY_POLICY_NOTES
                    and old_review is not None and candidate is not None
                    and candidate == cycle.get("p75IntervalDays")
                    and cycle.get("sampleCount", 0) >= 20
                    and history.get("orderDateCount", 0) >= 2
                    and candidate < float(old_review)
                    and ((supplier.get("leadTimeReference") or {}).get("supplier") or {}).get("quality") == "PROVISIONAL"):
                trial = calibrate(values, method, forecast.get("dailyForecast"),
                                  resolved.get("leadTimeDays"), candidate)
                reference["adaptiveReviewCandidate"] = trial
                if trial.get("quality") == "PROVISIONAL":
                    reference = dict(trial, adaptiveReviewCandidate=trial)
                    review_update = {"storedReviewDays": float(old_review),
                        "effectiveReviewDays": candidate, "supplierReviewDays": candidate,
                        "reviewPolicyPersisted": False, "reviewDaysSource": "ADAPTIVE_SUPPLIER_CYCLE"}
            if reference.get("reason") == "INSUFFICIENT_BACKTEST_HISTORY" and conn is not None:
                extended = fetch_demand(conn, [code], warehouse, SAFETY_EXTENDED_HISTORY_DAYS)
                if extended:
                    # Do not assume zero demand before the first observed movement.
                    first = min(date.fromisoformat(str(r["DemandDate"])[:10]) for r in extended)
                    days_history = min(SAFETY_EXTENDED_HISTORY_DAYS, (as_of - first).days)
                    if days_history > DEMAND_HISTORY_DAYS:
                        extended_values = [float(r["total"]) for r in build_daily_series(extended, as_of, days_history)]
                        trial = calibrate(extended_values, method, forecast.get("dailyForecast"),
                                          resolved.get("leadTimeDays"), resolved.get("reviewDays"))
                        trial["historyDays"] = days_history
                        trial["extendedHistory"] = True
                        stability = evaluate_extended_stability(extended_values, days_history)
                        trial.update(stability)
                        reference["extendedHistoryCandidate"] = trial
                        completion = ((supplier.get("leadTimeReference") or {}).get("supplier") or {})
                        if (EXTENDED_SAFETY_ENABLED and trial.get("quality") == "PROVISIONAL"
                                and stability["demandStabilityPassed"]
                                and completion.get("quality") == "PROVISIONAL"):
                            reference = dict(trial, extendedHistoryCandidate=trial)
                        else:
                            reference["extendedActivationReason"] = (
                                "SUPPLIER_COMPLETION_REVIEW" if completion.get("quality") != "PROVISIONAL"
                                else "DEMAND_STABILITY_OR_CALIBRATION_NOT_PASSED")
        reference.setdefault("historyDays", DEMAND_HISTORY_DAYS)
        forecast["safetyReference"] = reference
        days = reference.get("safetyDays")
        if reference.get("quality") == "PROVISIONAL" and days is not None:
            allowed = (code in FORECAST_AUTO_SAFETY_ITEM_CODES or
                       (ALLOW_LEGACY_SAFETY_UPLIFT and
                        policy.get("policyNotes") in LEGACY_SAFETY_POLICY_NOTES))
            source = None
            if stored is None:
                effective = days
                source = "EXTENDED_FORECAST_ERROR" if reference.get("extendedHistory") else "RUNTIME_FORECAST_ERROR"
            elif float(stored) >= days:
                effective = float(stored)
                source = "STORED_POLICY_SUFFICIENT"
            elif allowed:
                effective = days
                source = "ADAPTIVE_POLICY_UPLIFT"
            if source is not None:
                metadata = {
                    "safetySource": source,
                    "storedSafetyDays": float(stored) if stored is not None else None,
                    "adaptiveSafetyDays": days,
                    "effectiveSafetyDays": effective,
                    "safetyPolicyPersisted": False,
                    "safetyUpliftAuthorization": (
                        "EXPLICIT_ITEM_APPROVAL" if code in FORECAST_AUTO_SAFETY_ITEM_CODES
                        else "LEGACY_NOTES_OPERATOR_APPROVAL" if allowed else None
                    ),
                }
                if reference.get("extendedHistory"):
                    metadata.update({k: reference[k] for k in ("historyDays", "recentDemand365", "previousDemand365", "demandChangePercent", "demandStabilityPassed")})
                if review_update is not None:
                    policy["reviewDays"] = review_update["effectiveReviewDays"]
                    policy.update(review_update)
                policy["safetyDays"] = effective
                policy.update(metadata)
                policies[code] = policy
                forecast.update(metadata)
                continue
            reference["reason"] = "STORED_SAFETY_BELOW_CANDIDATE"
        if changed or (supplier.get("runtimeLeadTimeApproved") and policy.get("leadTimeDays") is None):
            forecast["quality"] = "REVIEW_REQUIRED"
            item["flags"] = sorted(set(item.get("flags", [])) | {"FORECAST_SAFETY_REVIEW_REQUIRED"})


def analyze_replenishment(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
    procurement_overrides=None,
    excluded_production_doc_entries=None,
    as_of=None,
    policies=None,
    horizon_days=PLANNING_HORIZON_DAYS,
):
    if not 1 <= horizon_days <= 365:
        raise ValueError(
            "Invalid planning horizon"
        )

    database_date = _get_database_date(conn)

    if isinstance(as_of, datetime):
        as_of = as_of.date()

    if isinstance(as_of, str):
        as_of = date.fromisoformat(as_of)

    if as_of is not None and as_of != database_date:
        raise ValueError(
            "Historical planning is not supported"
        )

    as_of = database_date

    policies = dict(policies or {})

    procurement_overrides = (
        procurement_overrides or {}
    )

    excluded_production_doc_entries = set(
        excluded_production_doc_entries or ()
    )

    # --------------------------------------------------
    # 1. Load repository data
    # --------------------------------------------------

    data = load_replenishment_data(
        conn,
        item_codes,
        warehouse,
    )

    codes = data["foundItemCodes"]

    if not codes:
        return {
            "asOf": as_of,
            "warehouse": warehouse,

            "requestedItemCodes":
                data["requestedItemCodes"],

            "foundItemCodes": [],

            "missingItemCodes":
                data["missingItemCodes"],

            "totalItems": 0,

            "summary": build_summary([]),

            "materialRequirements": (
                build_production_requirements(
                    [],
                    {},
                )
            ),

            "materialAvailability": analyze_material_availability([], as_of),
            "purchaseSuggestions": analyze_purchase_suggestions(
                items=[], as_of=as_of, policies=policies,
                horizon_days=horizon_days,
            ),
            "purchaseRecommendationSource": "purchaseSuggestions",
            "items": [],
        }

    results, bom_index = analyze_loaded_items(
        data, warehouse, as_of, procurement_overrides,
        excluded_production_doc_entries,
    )

    # --------------------------------------------------
    # 10. Replenishment planning
    # --------------------------------------------------

    align_forecast_safety(results, data["demand"], policies, as_of, conn, warehouse)

    planning_index = analyze_replenishment_plans(
        items=results,

        policies=policies,

        as_of=as_of,

        horizon_days=horizon_days,
    )

    for item in results:
        item_code = item["itemCode"]

        planning = planning_index[item_code]

        item["planning"] = planning

        flags = set(
            item.get("flags", [])
        )

        flags.update(
            planning.get("flags", [])
        )

        if planning.get("action") == "PRODUCE":
            flags.add(
                "MATERIAL_AVAILABILITY_NOT_VALIDATED"
            )

        item["flags"] = sorted(flags)

    # --------------------------------------------------
    # 11. Gross material requirements
    # --------------------------------------------------

    material_requirements = (
        build_production_requirements(
            results,
            bom_index,
        )
    )

    # Load only missing, same-warehouse, first-level BOM components.
    selected_codes = {item["itemCode"] for item in results}
    component_codes = set()
    for item in results:
        if item["planning"].get("action") != "PRODUCE":
            continue
        for component in (item.get("bom") or {}).get("components", []):
            if component.get("warehouse") == warehouse:
                code = component.get("itemCode")
                if code and code not in selected_codes:
                    component_codes.add(code)

    material_items = []
    missing_material_codes = []
    ordered_codes = sorted(component_codes)
    for offset in range(0, len(ordered_codes), 200):
        batch = ordered_codes[offset:offset + 200]
        material_data = load_replenishment_data(conn, batch, warehouse, data.get("supplierOrderCycles"))
        analyzed, _ = analyze_loaded_items(
            material_data, warehouse, as_of, procurement_overrides,
            excluded_production_doc_entries,
        )
        align_forecast_safety(analyzed, material_data["demand"], policies, as_of, conn, warehouse)
        material_items.extend(analyzed)
        missing_material_codes.extend(material_data["missingItemCodes"])

    material_availability = analyze_material_availability(
        items=results, as_of=as_of, material_items=material_items,
    )
    material_availability["additionalMaterialItemCodes"] = [
        item["itemCode"] for item in material_items
    ]
    material_availability["missingMaterialItemCodes"] = missing_material_codes

    plan_index = {
        (plan["itemCode"], plan["warehouse"]): plan
        for plan in material_availability["plans"]
    }
    for item in results:
        plan = plan_index.get((item["itemCode"], item["warehouse"]))
        if plan is None:
            continue
        item["materialAvailability"] = plan
        planning = item["planning"]
        planning["materialStatus"] = plan["status"]
        planning["feasibleProductionQty"] = plan["feasibleProductionQty"]
        planning["unfulfilledProductionQty"] = plan["unfulfilledProductionQty"]
        planning["productionExecutionReady"] = False
        flags = set(item["flags"])
        flags.update(plan.get("flags", []))
        if plan["status"] != "REVIEW_REQUIRED":
            flags.discard("MATERIAL_AVAILABILITY_NOT_VALIDATED")
        flags.add("PRODUCTION_CAPACITY_NOT_VALIDATED")
        if plan["status"] != "FEASIBLE":
            flags.add("PRODUCTION_MATERIAL_CONSTRAINT")
        item["flags"] = sorted(flags)

    # --------------------------------------------------
    # 12. Summary
    # --------------------------------------------------

    # Unified purchasing: reuse the loaded material data.
    # Legacy planning quantities remain diagnostic, not additive.
    purchase_suggestions = analyze_purchase_suggestions(
        items=results,
        as_of=as_of,
        material_items=material_items,
        material_availability=material_availability,
        policies=policies,
        horizon_days=horizon_days,
    )

    purchase_index = {
        (entry["itemCode"], entry["warehouse"]): entry
        for entry in purchase_suggestions["items"]
    }
    for item in results:
        entry = purchase_index.get((item["itemCode"], item["warehouse"]))
        if entry is not None:
            item["purchaseSuggestion"] = entry

    summary = build_summary(results)

    # --------------------------------------------------
    # 13. Sort by priority
    # --------------------------------------------------

    results = sort_replenishment_items(
        results
    )

    # --------------------------------------------------
    # 14. Response
    # --------------------------------------------------

    return {
        "asOf": as_of,
        "warehouse": warehouse,

        "requestedItemCodes":
            data["requestedItemCodes"],

        "foundItemCodes":
            data["foundItemCodes"],

        "missingItemCodes":
            data["missingItemCodes"],

        "totalItems": len(results),

        "summary": summary,

        "materialRequirements":
            material_requirements,

        "materialAvailability": material_availability,

        "purchaseSuggestions": purchase_suggestions,
        "purchaseRecommendationSource": "purchaseSuggestions",

        "items": results,
    }