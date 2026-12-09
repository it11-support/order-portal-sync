import math

from collections import defaultdict
from datetime import date, datetime, timedelta

from .config import WAREHOUSE_CODE


EPSILON = 0.000001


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


def _material_key(item_code, warehouse):
    return item_code, warehouse


# ==================================================
# MATERIAL INDEX
# ==================================================

def build_material_index(items):
    index = {}

    for item in items:
        key = _material_key(
            item["itemCode"],
            item.get("warehouse", WAREHOUSE_CODE),
        )

        index[key] = item

    return index


# ==================================================
# PRODUCTION PLAN EXTRACTION
# ==================================================

def extract_production_plans(items, as_of):
    as_of = _to_date(as_of)

    plans = []

    for item in items:
        planning = item.get("planning") or {}

        if planning.get("action") != "PRODUCE":
            continue

        production_qty = _number(
            planning.get("suggestedProductionQty")
        )

        if production_qty <= 0:
            continue

        policy = planning.get("policy") or {}

        expected_date = _to_date(
            planning.get("expectedReplenishmentDate")
        )

        lead_time = policy.get("leadTimeDays")

        required_date = None

        if expected_date is not None and lead_time is not None:
            required_date = max(
                as_of,
                expected_date - timedelta(
                    days=int(lead_time)
                ),
            )

        plans.append({
            "itemCode": item["itemCode"],
            "itemName": item["itemName"],
            "warehouse": item.get(
                "warehouse",
                WAREHOUSE_CODE,
            ),
            "productionQty": production_qty,
            "expectedDate": expected_date,
            "requiredDate": required_date,
            "priority": planning.get("priority"),
            "daysUntilStockout": planning.get(
                "daysUntilStockout"
            ),
            "orderMultiple": policy.get(
                "orderMultiple"
            ),
            "minOrderQty": policy.get(
                "minOrderQty"
            ),
            "bom": item.get("bom"),
        })

    return plans


# ==================================================
# PRODUCTION PRIORITY
# ==================================================

def sort_production_plans(plans):
    priority_order = {
        "CRITICAL": 0,
        "HIGH": 1,
        "MEDIUM": 2,
        "REVIEW": 3,
        "LOW": 4,
    }

    def sort_key(plan):
        days = plan.get("daysUntilStockout")

        return (
            plan.get("requiredDate") or date.max,

            priority_order.get(
                plan.get("priority"),
                99,
            ),

            days if days is not None else float("inf"),

            plan["itemCode"],
        )

    return sorted(plans, key=sort_key)


# ==================================================
# FORECAST COMPOSITION
# ==================================================

def calculate_forecast_composition(item, is_material=True):
    demand = item.get("demand") or {}

    forecast = demand.get("forecast") or {}

    daily_forecast = forecast.get("dailyForecast")
    prefix = "MATERIAL_" if is_material else ""

    sales_demand = max(
        0.0,
        _number(demand.get("salesDemand365")),
    )

    production_demand = max(
        0.0,
        _number(demand.get("productionDemand365")),
    )

    total_demand = (
        sales_demand + production_demand
    )

    result = {
        "dailyForecast": daily_forecast,
        "salesShare": None,
        "productionShare": None,
        "dailySalesForecast": None,
        "dailyProductionForecast": None,
        "forecastQuality": forecast.get("quality"),
        "flags": [],
    }

    if daily_forecast is None:
        result["flags"].append(
            "MISSING_" + prefix + "FORECAST"
        )

        return result

    daily_forecast = _number(daily_forecast)

    if daily_forecast < 0:
        result["flags"].append(
            "INVALID_" + prefix + "FORECAST"
        )

        return result

    if total_demand <= 0:
        if daily_forecast == 0:
            result.update({
                "salesShare": 0.0,
                "productionShare": 0.0,
                "dailySalesForecast": 0.0,
                "dailyProductionForecast": 0.0,
            })

        else:
            result["flags"].append(
                "UNKNOWN_FORECAST_COMPOSITION"
            )

        return result

    sales_share = sales_demand / total_demand

    production_share = (
        production_demand / total_demand
    )

    result.update({
        "salesShare": sales_share,

        "productionShare": production_share,

        "dailySalesForecast": (
            daily_forecast * sales_share
        ),

        "dailyProductionForecast": (
            daily_forecast * production_share
        ),
    })

    if forecast.get("quality") == "REVIEW_REQUIRED":
        result["flags"].append(
            prefix + "FORECAST_REVIEW_REQUIRED"
        )

    return result


# ==================================================
# MATERIAL SUPPLY SCHEDULE
# ==================================================

def build_material_supply_schedule(item, as_of):
    schedule = defaultdict(float)

    unresolved = []

    for row in item.get("purchaseOrders", []):
        qty = _number(row.get("IncomingQty"))

        if qty <= 0:
            continue

        expected_date = _to_date(
            row.get("ExpectedDate")
        )

        if (
            expected_date is None
            or expected_date < as_of
            or row.get("ArrivalStatus") not in (
                "EXPECTED",
                "DUE_TODAY",
            )
        ):
            unresolved.append({
                "source": "PURCHASE",
                "docEntry": row.get("DocEntry"),
                "docNum": row.get("DocNum"),
                "qty": qty,
                "expectedDate": expected_date,
            })

            continue

        schedule[expected_date] += qty

    production = item.get("production") or {}

    for row in production.get("incoming", []):
        qty = _number(row.get("remainingQty"))

        if qty <= 0:
            continue

        expected_date = _to_date(
            row.get("expectedDate")
        )

        if expected_date is None or expected_date < as_of:
            unresolved.append({
                "source": "PRODUCTION",
                "docEntry": row.get("docEntry"),
                "docNum": row.get("docNum"),
                "qty": qty,
                "expectedDate": expected_date,
            })

            continue

        schedule[expected_date] += qty

    return {
        "schedule": dict(schedule),
        "unresolved": unresolved,
    }


# ==================================================
# EXISTING MATERIAL DEMAND
# ==================================================

def build_material_demand_schedule(item, as_of):
    sales = defaultdict(float)

    production = defaultdict(float)

    total_committed = 0.0

    for row in item.get("salesOrders", []):
        qty = max(
            0.0,
            _number(row.get("CommittedQty")),
        )

        required_date = _to_date(
            row.get("RequiredDate")
        )

        required_date = max(
            as_of,
            required_date or as_of,
        )

        sales[required_date] += qty

        total_committed += qty

    commitments = (
        item.get("productionCommitments") or {}
    )

    for row in commitments.get("commitments", []):
        if row.get("state") in ("EXCLUDED", "INACTIVE"):
            continue

        qty = max(
            0.0,
            _number(row.get("committedQty")),
        )

        required_date = _to_date(
            row.get("requiredDate")
        )

        required_date = max(
            as_of,
            required_date or as_of,
        )

        production[required_date] += qty

        total_committed += qty

    stock = item.get("stock") or {}

    planning_committed = _number(
        stock.get("planningCommitted")
    )

    unresolved_committed = max(
        0.0,
        planning_committed - total_committed,
    )

    return {
        "sales": dict(sales),
        "production": dict(production),
        "unresolvedCommitted": unresolved_committed,
    }


# ==================================================
# MATERIAL PROJECTION
# ==================================================

def project_material_stock(
    item,
    as_of,
    required_date,
    allocations=None,
    is_material=True,
):
    as_of = _to_date(as_of)

    required_date = _to_date(required_date)

    if required_date is None:
        raise ValueError(
            "Material required date is missing"
        )

    if required_date < as_of:
        required_date = as_of

    if (required_date - as_of).days > 365:
        raise ValueError(
            "Material projection exceeds 365 days"
        )

    allocations = allocations or {}

    stock = item.get("stock") or {}

    composition = calculate_forecast_composition(
        item, is_material=is_material
    )

    supply = build_material_supply_schedule(
        item,
        as_of,
    )

    demand = build_material_demand_schedule(
        item,
        as_of,
    )

    flags = set(composition["flags"])

    if supply["unresolved"]:
        flags.add("UNRESOLVED_MATERIAL_SUPPLY")

    if demand["unresolvedCommitted"] > EPSILON:
        flags.add("UNRESOLVED_MATERIAL_COMMITMENT")

    sales_forecast = composition[
        "dailySalesForecast"
    ]

    production_forecast = composition[
        "dailyProductionForecast"
    ]

    if (
        sales_forecast is None
        or production_forecast is None
    ):
        return {
            "status": "REVIEW_REQUIRED",
            "availableForProduction": None,
            "projection": [],
            "flags": sorted(flags),
        }

    balance = (
        _number(stock.get("onHand"))
        - demand["unresolvedCommitted"]
    )

    projection = []

    first_stockout_date = None

    total_incoming = 0.0

    total_allocated = 0.0

    available_for_production = 0.0

    horizon = (
        required_date - as_of
    ).days + 1

    for offset in range(horizon):
        current_date = as_of + timedelta(
            days=offset
        )

        opening = balance

        incoming = supply["schedule"].get(
            current_date,
            0.0,
        )

        confirmed_sales = demand["sales"].get(
            current_date,
            0.0,
        )

        confirmed_production = demand[
            "production"
        ].get(
            current_date,
            0.0,
        )

        allocated_production = _number(
            allocations.get(current_date)
        )

        # Consume sales forecast independently.

        residual_sales_forecast = max(
            0.0,
            sales_forecast - confirmed_sales,
        )

        total_sales_demand = (
            confirmed_sales
            + residual_sales_forecast
        )

        # Consume production forecast independently.

        known_production_demand = (
            confirmed_production
            + allocated_production
        )

        residual_production_forecast = max(
            0.0,
            production_forecast
            - known_production_demand,
        )

        total_production_demand = (
            known_production_demand
            + residual_production_forecast
        )

        # Available for a new production allocation.
        # Residual production forecast can be consumed
        # by the new allocation.

        future_committed = sum(qty for day, qty in demand["sales"].items() if day > current_date) + sum(qty for day, qty in demand["production"].items() if day > current_date)

        available_for_production = max(
            0.0,

            opening
            + incoming
            - total_sales_demand
            - known_production_demand
            - future_committed,
        )

        total_demand = (
            total_sales_demand
            + total_production_demand
        )

        balance = (
            opening
            + incoming
            - total_demand
        )

        total_incoming += incoming

        total_allocated += allocated_production

        if (
            balance < -EPSILON
            and first_stockout_date is None
        ):
            first_stockout_date = current_date

        projection.append({
            "date": current_date,

            "openingStock": _round_qty(opening),

            "incoming": _round_qty(incoming),

            "confirmedSales": _round_qty(
                confirmed_sales
            ),

            "confirmedProduction": _round_qty(
                confirmed_production
            ),

            "allocatedProduction": _round_qty(
                allocated_production
            ),

            "salesForecast": _round_qty(
                sales_forecast
            ),

            "productionForecast": _round_qty(
                production_forecast
            ),

            "residualSalesForecast": _round_qty(
                residual_sales_forecast
            ),

            "residualProductionForecast": _round_qty(
                residual_production_forecast
            ),

            "totalDemand": _round_qty(
                total_demand
            ),

            "projectedStock": _round_qty(balance),

            "availableForProduction": _round_qty(
                available_for_production
            ),

            "shortageQty": _round_qty(
                max(0.0, -balance)
            ),
        })

    return {
        "status": "PROJECTED",

        "requiredDate": required_date,

        "availableForProduction": _round_qty(
            available_for_production
        ),

        "projectedStock": _round_qty(balance),

        "incomingUntilRequiredDate": _round_qty(
            total_incoming
        ),

        "allocatedUntilRequiredDate": _round_qty(
            total_allocated
        ),

        "firstStockoutDate": first_stockout_date,

        "forecastComposition": composition,

        "projection": projection,

        "flags": sorted(flags),
    }


# ==================================================
# MATERIAL REQUIREMENTS
# ==================================================

def build_plan_requirements(plan):
    bom = plan.get("bom") or {}

    if not bom.get("isValid"):
        return []

    requirements = {}

    for component in bom.get("components", []):
        item_code = component["itemCode"]

        warehouse = component.get(
            "warehouse",
            plan["warehouse"],
        )

        qty_per_unit = _number(
            component.get("qtyPerFinishedUnit")
        )

        if qty_per_unit <= 0:
            raise ValueError(
                "Invalid BOM component quantity"
            )

        key = _material_key(
            item_code,
            warehouse,
        )

        if key not in requirements:
            requirements[key] = {
                "itemCode": item_code,

                "itemName": component.get(
                    "itemName"
                ),

                "warehouse": warehouse,

                "inventoryUom": component.get(
                    "inventoryUom"
                ),

                "purchaseUom": component.get(
                    "purchaseUom"
                ),

                "purchasePack": component.get(
                    "purchasePack"
                ),

                "preferredVendor": component.get(
                    "preferredVendor"
                ),

                "qtyPerFinishedUnit": 0.0,

                "requiredQty": 0.0,
            }

        requirements[key][
            "qtyPerFinishedUnit"
        ] += qty_per_unit

        requirements[key]["requiredQty"] += (
            qty_per_unit
            * plan["productionQty"]
        )

    return list(requirements.values())


# ==================================================
# MATERIAL AVAILABILITY
# ==================================================

def analyze_material_requirement(
    requirement,
    material_index,
    allocations,
    as_of,
    required_date,
):
    key = _material_key(
        requirement["itemCode"],
        requirement["warehouse"],
    )

    material = material_index.get(key)

    required_qty = _number(
        requirement["requiredQty"]
    )

    result = {
        **requirement,

        "requiredDate": required_date,

        "onHand": None,

        "planningAvailable": None,

        "availableAtRequiredDate": None,

        "shortageQty": None,

        "maximumProducibleQty": None,
        "allocatedQty": 0.0,
        "unallocatedRequirementQty": required_qty,

        "status": "REVIEW_REQUIRED",

        "flags": [],
    }

    if material is None:
        result["flags"].append(
            "MATERIAL_DATA_NOT_LOADED"
        )

        return result

    stock = material.get("stock") or {}

    result["onHand"] = stock.get("onHand")

    result["planningAvailable"] = stock.get(
        "planningAvailable"
    )

    projection = project_material_stock(
        item=material,

        as_of=as_of,

        required_date=required_date,

        allocations=allocations.get(key, {}),
    )

    flags = set(projection.get("flags", []))

    blocking_flags = {
        "NEGATIVE_STOCK",
        "NEGATIVE_COMMITTED",
        "COMMITTED_MISMATCH",
        "INCOMING_MISMATCH",
        "PRODUCTION_SUPPLY_REVIEW",
        "PRODUCTION_COMMITMENT_REVIEW",
        "UNRESOLVED_MATERIAL_COMMITMENT",
    }

    flags.update(
        flag

        for flag in material.get("flags", [])

        if flag in blocking_flags
    )

    available = projection.get(
        "availableForProduction"
    )

    result["projection"] = projection

    if available is None:
        result["flags"] = sorted(flags)

        return result

    shortage = max(
        0.0,
        required_qty - available,
    )

    qty_per_unit = _number(
        requirement["qtyPerFinishedUnit"]
    )

    maximum_producible = (
        available / qty_per_unit
    )

    result.update({
        "availableAtRequiredDate": _round_qty(
            available
        ),

        "shortageQty": _round_qty(shortage),

        "maximumProducibleQty": _round_qty(
            maximum_producible
        ),
    })

    if flags.intersection(blocking_flags):
        result["status"] = "REVIEW_REQUIRED"

    elif shortage > EPSILON:
        result["status"] = "SHORTAGE"

        flags.add("INSUFFICIENT_MATERIAL")

    else:
        result["status"] = "AVAILABLE"

    result["flags"] = sorted(flags)

    return result


# ==================================================
# PRODUCTION FEASIBILITY
# ==================================================

def analyze_production_feasibility(
    plan,
    material_index,
    allocations,
    as_of,
):
    result = {
        "itemCode": plan["itemCode"],

        "itemName": plan["itemName"],

        "warehouse": plan["warehouse"],

        "productionQty": plan["productionQty"],

        "requiredDate": plan["requiredDate"],

        "expectedDate": plan["expectedDate"],

        "priority": plan["priority"],

        "maximumProducibleQty": None,

        "feasibleProductionQty": 0.0,

        "unfulfilledProductionQty": (
            plan["productionQty"]
        ),

        "status": "REVIEW_REQUIRED",

        "materials": [],

        "flags": [],
    }

    if plan["requiredDate"] is None:
        result["flags"].append(
            "MISSING_PRODUCTION_REQUIRED_DATE"
        )

        return result

    requirements = build_plan_requirements(plan)

    if not requirements:
        result["flags"].append(
            "INVALID_OR_EMPTY_BOM"
        )

        return result

    materials = []

    flags = set()

    for requirement in requirements:
        analysis = analyze_material_requirement(
            requirement=requirement,

            material_index=material_index,

            allocations=allocations,

            as_of=as_of,

            required_date=plan["requiredDate"],
        )

        materials.append(analysis)

        flags.update(
            analysis.get("flags", [])
        )

    result["materials"] = materials

    capacities = [
        material["maximumProducibleQty"]

        for material in materials

        if material["maximumProducibleQty"]
        is not None
    ]

    if len(capacities) != len(materials):
        flags.add("INCOMPLETE_MATERIAL_DATA")

        result["flags"] = sorted(flags)

        return result

    maximum_producible = min(capacities)

    result["maximumProducibleQty"] = _round_qty(
        maximum_producible
    )

    if any(
        material["status"] == "REVIEW_REQUIRED"

        for material in materials
    ):
        flags.add("MATERIAL_REVIEW_REQUIRED")

        result["flags"] = sorted(flags)

        return result

    order_multiple = _number(
        plan.get("orderMultiple")
    )

    if order_multiple <= 0:
        flags.add("INVALID_PRODUCTION_MULTIPLE")

        result["flags"] = sorted(flags)

        return result

    feasible_qty = min(
        plan["productionQty"],
        maximum_producible,
    )

    feasible_qty = (
        math.floor(
            (feasible_qty + EPSILON)
            / order_multiple
        )
        * order_multiple
    )

    min_order_qty = _number(
        plan.get("minOrderQty")
    )

    if feasible_qty < min_order_qty:
        feasible_qty = 0.0

        flags.add(
            "BELOW_MINIMUM_PRODUCTION_QUANTITY"
        )

    unfulfilled_qty = max(
        0.0,
        plan["productionQty"] - feasible_qty,
    )

    result.update({
        "feasibleProductionQty": _round_qty(
            feasible_qty
        ),

        "unfulfilledProductionQty": _round_qty(
            unfulfilled_qty
        ),
    })

    if unfulfilled_qty <= EPSILON:
        result["status"] = "FEASIBLE"

    elif feasible_qty > EPSILON:
        result["status"] = "PARTIALLY_FEASIBLE"

        flags.add("PARTIAL_PRODUCTION_ONLY")

    else:
        result["status"] = "BLOCKED"

        flags.add("PRODUCTION_BLOCKED_BY_MATERIAL")

    result["flags"] = sorted(flags)

    return result


# ==================================================
# MATERIAL ALLOCATION
# ==================================================

def allocate_production_materials(
    plan_result,
    allocations,
):
    feasible_qty = _number(
        plan_result.get("feasibleProductionQty")
    )

    if feasible_qty <= 0:
        return

    if plan_result["status"] not in (
        "FEASIBLE",
        "PARTIALLY_FEASIBLE",
    ):
        return

    required_date = plan_result["requiredDate"]

    for material in plan_result["materials"]:
        key = _material_key(
            material["itemCode"],
            material["warehouse"],
        )

        allocated_qty = (
            feasible_qty
            * material["qtyPerFinishedUnit"]
        )

        allocations[key][required_date] += (
            allocated_qty
        )

        material["allocatedQty"] = _round_qty(
            allocated_qty
        )

        material["unallocatedRequirementQty"] = (
            _round_qty(
                max(
                    0.0,

                    material["requiredQty"]
                    - allocated_qty,
                )
            )
        )


# ==================================================
# NET MATERIAL REQUIREMENTS
# ==================================================

def calculate_net_material_requirements(
    plans,
    material_index,
    as_of,
):
    grouped = {}

    requested_allocations = defaultdict(
        lambda: defaultdict(float)
    )
    feasible_allocations = defaultdict(lambda: defaultdict(float))

    for plan in plans:
        required_date = plan.get("requiredDate")

        for material in plan.get("materials", []):
            key = _material_key(
                material["itemCode"],
                material["warehouse"],
            )

            if key not in grouped:
                grouped[key] = {
                    "itemCode": material["itemCode"],

                    "itemName": material.get(
                        "itemName"
                    ),

                    "warehouse": material["warehouse"],

                    "inventoryUom": material.get(
                        "inventoryUom"
                    ),

                    "preferredVendor": material.get(
                        "preferredVendor"
                    ),

                    "grossRequiredQty": 0.0,

                    "allocatedQty": 0.0,

                    "unallocatedRequirementQty": 0.0,

                    "netRequiredQty": None,

                    "firstRequiredDate": required_date,

                    "lastRequiredDate": required_date,

                    "status": "REVIEW_REQUIRED",

                    "sources": [],

                    "flags": [],
                }

            entry = grouped[key]

            required_qty = _number(
                material.get("requiredQty")
            )

            allocated_qty = _number(
                material.get("allocatedQty")
            )

            entry["grossRequiredQty"] += required_qty

            entry["allocatedQty"] += allocated_qty

            if required_date is not None:
                requested_allocations[key][
                    required_date
                ] += required_qty
                feasible_allocations[key][required_date] += allocated_qty

                if entry["firstRequiredDate"] is None:
                    entry["firstRequiredDate"] = (
                        required_date
                    )

                if entry["lastRequiredDate"] is None:
                    entry["lastRequiredDate"] = (
                        required_date
                    )

                entry["firstRequiredDate"] = min(
                    entry["firstRequiredDate"],
                    required_date,
                )

                entry["lastRequiredDate"] = max(
                    entry["lastRequiredDate"],
                    required_date,
                )

            entry["sources"].append({
                "parentItemCode": plan["itemCode"],

                "requiredDate": required_date,

                "productionQty": plan["productionQty"],

                "requiredQty": required_qty,

                "allocatedQty": allocated_qty,
            })

            entry["flags"] = sorted(
                set(entry["flags"])
                | set(material.get("flags", []))
            )

    for key, entry in grouped.items():
        entry["unallocatedRequirementQty"] = (
            _round_qty(
                max(
                    0.0,

                    entry["grossRequiredQty"]
                    - entry["allocatedQty"],
                )
            )
        )

        material = material_index.get(key)

        required_date = entry["lastRequiredDate"]

        if material is None or required_date is None:
            continue

        projection = project_material_stock(
            item=material,

            as_of=as_of,

            required_date=required_date,

            allocations=requested_allocations[key],
        )

        rows = projection.get("projection", [])

        if not rows:
            continue

        # Compare full requested material demand
        # against the projected available supply.
        #
        # Do not sum individual shortages because
        # the same shortage can carry across dates.

        peak_shortage = max(
            row["shortageQty"]

            for row in rows
        )

        entry["netRequiredQty"] = _round_qty(
            peak_shortage
        )

        entry["requestedProjection"] = projection
        entry["projection"] = project_material_stock(
            item=material, as_of=as_of, required_date=required_date,
            allocations=feasible_allocations[key],
        )

        entry["flags"] = sorted(
            set(entry["flags"])
            | set(projection.get("flags", []))
        )

        if any(
            material_row["status"] == "REVIEW_REQUIRED"

            for plan in plans

            for material_row in plan.get(
                "materials",
                [],
            )

            if _material_key(
                material_row["itemCode"],
                material_row["warehouse"],
            ) == key
        ):
            entry["status"] = "REVIEW_REQUIRED"

        elif peak_shortage > EPSILON:
            entry["status"] = "SHORTAGE"

        else:
            entry["status"] = "AVAILABLE"

    return list(grouped.values())


# ==================================================
# SUMMARY
# ==================================================

def build_material_summary(plans, materials):
    summary = {
        "totalProductionPlans": len(plans),

        "feasiblePlans": 0,

        "partiallyFeasiblePlans": 0,

        "blockedPlans": 0,

        "reviewPlans": 0,

        "totalMaterials": len(materials),

        "availableMaterials": 0,

        "shortageMaterials": 0,

        "reviewMaterials": 0,

        "missingMaterialData": 0,
    }

    plan_status_fields = {
        "FEASIBLE": "feasiblePlans",

        "PARTIALLY_FEASIBLE": (
            "partiallyFeasiblePlans"
        ),

        "BLOCKED": "blockedPlans",

        "REVIEW_REQUIRED": "reviewPlans",
    }

    material_status_fields = {
        "AVAILABLE": "availableMaterials",

        "SHORTAGE": "shortageMaterials",

        "REVIEW_REQUIRED": "reviewMaterials",
    }

    for plan in plans:
        field = plan_status_fields.get(
            plan["status"],
            "reviewPlans",
        )

        summary[field] += 1

    for material in materials:
        field = material_status_fields.get(
            material["status"],
            "reviewMaterials",
        )

        summary[field] += 1

        if "MATERIAL_DATA_NOT_LOADED" in (
            material.get("flags", [])
        ):
            summary["missingMaterialData"] += 1

    return summary


# ==================================================
# MAIN MATERIAL PLANNING SERVICE
# ==================================================

def analyze_material_availability(
    items,
    as_of,
    material_items=None,
):
    as_of = _to_date(as_of)

    if as_of is None:
        raise ValueError("as_of is required")

    material_index = build_material_index(
        material_items or []
    )

    material_index.update(
        build_material_index(items)
    )

    plans = extract_production_plans(
        items,
        as_of,
    )

    plans = sort_production_plans(plans)

    allocations = defaultdict(
        lambda: defaultdict(float)
    )

    results = []

    for plan in plans:
        analysis = analyze_production_feasibility(
            plan=plan,

            material_index=material_index,

            allocations=allocations,

            as_of=as_of,
        )

        allocate_production_materials(
            plan_result=analysis,

            allocations=allocations,
        )

        results.append(analysis)

    materials = calculate_net_material_requirements(
        plans=results,

        material_index=material_index,

        as_of=as_of,
    )

    summary = build_material_summary(
        results,
        materials,
    )

    if not results:
        status = "NO_PRODUCTION_REQUIRED"

    elif summary["reviewPlans"] > 0:
        status = "REVIEW_REQUIRED"

    elif (
        summary["blockedPlans"] > 0

        or summary["partiallyFeasiblePlans"] > 0
    ):
        status = "MATERIAL_CONSTRAINT"

    else:
        status = "FEASIBLE"

    return {
        "asOf": as_of,

        "status": status,

        "availabilityValidated": (
            bool(results)
            and summary["reviewPlans"] == 0
        ),

        "validationScope": "PROJECTED_MATERIAL_ONLY",

        "requirementType": (
            "NET_MATERIAL_REQUIREMENTS"
        ),

        "allocationMethod": (
            "REQUIRED_DATE_THEN_PRIORITY"
        ),

        "summary": summary,

        "plans": results,

        "materials": materials,
    }