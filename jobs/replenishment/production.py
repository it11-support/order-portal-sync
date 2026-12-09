import math

from collections import defaultdict
from datetime import date, datetime

from .config import WAREHOUSE_CODE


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


def _group_rows(rows, key):
    grouped = defaultdict(list)

    for row in rows:
        grouped[row[key]].append(row)

    return grouped


# ==================================================
# PROCUREMENT METHOD
# ==================================================

def analyze_procurement(
    items,
    procurement_rows,
    overrides=None,
):
    overrides = overrides or {}

    history = {
        row["ItemCode"]: row
        for row in procurement_rows
    }

    result = {}

    for item in items:
        item_code = item["ItemCode"]

        row = history.get(item_code, {})

        sap_method = item.get(
            "SAPProcurementMethod"
        )

        observed_method = row.get(
            "ObservedProcurementMethod",
            "REVIEW_REQUIRED",
        )

        has_bom = bool(
            item.get("HasProductionBOM")
        )

        flags = []

        master_method = {
            "B": "PURCHASE",
            "M": "PRODUCTION",
        }.get(sap_method, "UNKNOWN")

        if (
            observed_method in (
                "PURCHASE",
                "PRODUCTION",
            )
            and observed_method != master_method
        ):
            flags.append(
                "PROCUREMENT_METHOD_MISMATCH"
            )

        effective_method = observed_method

        source = "HISTORY"

        if item_code in overrides:
            effective_method = overrides[item_code]

            if effective_method not in (
                "PURCHASE",
                "PRODUCTION",
                "REVIEW_REQUIRED",
            ):
                raise ValueError(
                    f"Invalid procurement override: "
                    f"{item_code}"
                )

            source = "MANUAL_OVERRIDE"

        elif observed_method == "HYBRID":
            effective_method = "REVIEW_REQUIRED"

            flags.append(
                "HYBRID_PROCUREMENT"
            )

        if (
            effective_method == "PRODUCTION"
            and not has_bom
        ):
            effective_method = "REVIEW_REQUIRED"

            flags.append(
                "MISSING_PRODUCTION_BOM"
            )

        if effective_method == "REVIEW_REQUIRED":
            flags.append(
                "PROCUREMENT_REVIEW_REQUIRED"
            )

        result[item_code] = {
            "itemCode": item_code,

            "sapProcurementMethod": sap_method,
            "masterProcurementMethod": master_method,

            "observedProcurementMethod":
                observed_method,

            "effectiveProcurementMethod":
                effective_method,

            "methodSource": source,

            "hasProductionBOM": has_bom,

            "purchaseReceiptQty": _number(
                row.get("PurchaseReceiptQty")
            ),

            "productionReceiptQty": _number(
                row.get("ProductionReceiptQty")
            ),

            "otherReceiptQty": _number(
                row.get("OtherReceiptQty")
            ),

            "lastPurchaseDate": row.get(
                "LastPurchaseDate"
            ),

            "lastProductionDate": row.get(
                "LastProductionDate"
            ),

            "flags": flags,
        }

    return result


# ==================================================
# PRODUCTION ORDER QUALITY
# ==================================================

def classify_production_order(
    row,
    as_of,
    excluded_doc_entries=None,
):
    excluded = set(
        excluded_doc_entries or ()
    )

    as_of = _to_date(as_of)

    doc_entry = row["DocEntry"]

    status = row.get("ProductionStatus")

    due_date = _to_date(
        row.get("ExpectedDate")
        or row.get("RequiredDate")
    )

    if doc_entry in excluded:
        return "EXCLUDED"

    if status not in ("P", "R"):
        return "INACTIVE"

    if due_date is None:
        return "UNKNOWN_ETA"

    if due_date < as_of:
        return "OVERDUE"

    if status == "P":
        return "PLANNED"

    return "RELEASED"


# ==================================================
# OPEN PRODUCTION SUPPLY
# ==================================================

def analyze_open_production(
    rows,
    as_of,
    excluded_doc_entries=None,
):
    grouped = _group_rows(
        rows,
        "ItemCode",
    )

    result = {}

    for item_code, orders in grouped.items():
        total_qty = 0.0
        released_qty = 0.0
        planned_qty = 0.0
        review_qty = 0.0
        excluded_qty = 0.0

        incoming = []
        details = []
        flags = set()

        for row in orders:
            qty = max(
                0.0,
                _number(row["RemainingQty"]),
            )

            if qty <= 0:
                continue

            total_qty += qty

            state = classify_production_order(
                row,
                as_of,
                excluded_doc_entries,
            )

            expected_date = _to_date(
                row.get("ExpectedDate")
            )

            detail = {
                "docEntry": row["DocEntry"],
                "docNum": row["DocNum"],

                "productionStatus":
                    row["ProductionStatus"],

                "expectedDate": expected_date,

                "remainingQty": qty,
                "state": state,
            }

            details.append(detail)

            if state == "RELEASED":
                released_qty += qty

                incoming.append(detail)

            elif state == "PLANNED":
                planned_qty += qty

                flags.add(
                    "UNRELEASED_PRODUCTION"
                )

            elif state == "EXCLUDED":
                excluded_qty += qty

                flags.add(
                    "EXCLUDED_PRODUCTION_ORDER"
                )

            else:
                review_qty += qty

                flags.add(
                    "PRODUCTION_SUPPLY_REVIEW"
                )

        result[item_code] = {
            "itemCode": item_code,

            "totalProductionIncoming": total_qty,

            "releasedIncoming": released_qty,
            "plannedIncoming": planned_qty,

            "reviewIncoming": review_qty,
            "excludedIncoming": excluded_qty,

            "eligibleIncoming": released_qty,

            "incoming": incoming,
            "orders": details,

            "flags": sorted(flags),
        }

    return result


# ==================================================
# PRODUCTION MATERIAL COMMITMENTS
# ==================================================

def analyze_production_commitments(
    rows,
    as_of,
    excluded_doc_entries=None,
):
    grouped = _group_rows(
        rows,
        "ItemCode",
    )

    result = {}

    for item_code, commitments in grouped.items():
        total_qty = 0.0
        released_qty = 0.0
        planned_qty = 0.0
        review_qty = 0.0
        excluded_qty = 0.0

        details = []
        flags = set()

        for row in commitments:
            qty = max(
                0.0,
                _number(row["CommittedQty"]),
            )

            if qty <= 0:
                continue

            total_qty += qty

            state = classify_production_order(
                row,
                as_of,
                excluded_doc_entries,
            )

            if state == "RELEASED":
                released_qty += qty

            elif state == "PLANNED":
                planned_qty += qty

            elif state == "EXCLUDED":
                excluded_qty += qty

                flags.add(
                    "EXCLUDED_PRODUCTION_COMMITMENT"
                )

            else:
                review_qty += qty

                flags.add(
                    "PRODUCTION_COMMITMENT_REVIEW"
                )

            details.append({
                "docEntry": row["DocEntry"],
                "docNum": row["DocNum"],

                "parentItemCode":
                    row["ParentItemCode"],

                "requiredDate": _to_date(
                    row.get("RequiredDate")
                ),

                "committedQty": qty,

                "state": state,
            })

        result[item_code] = {
            "itemCode": item_code,

            "totalProductionCommitted": total_qty,

            "releasedCommitted": released_qty,
            "plannedCommitted": planned_qty,

            "reviewCommitted": review_qty,
            "excludedCommitted": excluded_qty,

            # Preserve unresolved commitments.
            # Only explicitly excluded orders
            # are removed from planning.
            "planningCommitted": (
                total_qty - excluded_qty
            ),

            "commitments": details,

            "flags": sorted(flags),
        }

    return result


# ==================================================
# BOM VALIDATION
# ==================================================

def build_bom_index(
    rows,
    warehouse=WAREHOUSE_CODE,
):
    grouped = _group_rows(
        rows,
        "ParentItemCode",
    )

    result = {}

    for parent_code, components in grouped.items():
        flags = set()

        output_qty = _number(
            components[0]["OutputQty"]
        )

        if output_qty <= 0:
            flags.add("INVALID_BOM_OUTPUT_QTY")

        indexed_components = {}

        for row in components:
            component_code = row[
                "ComponentItemCode"
            ]

            component_qty = _number(
                row["ComponentQty"]
            )

            component_warehouse = row.get(
                "ComponentWarehouse"
            )

            row_output_qty = _number(
                row["OutputQty"]
            )

            if row_output_qty != output_qty:
                flags.add(
                    "INCONSISTENT_BOM_OUTPUT_QTY"
                )

            if component_qty <= 0:
                flags.add(
                    "INVALID_COMPONENT_QTY"
                )

            if component_code == parent_code:
                flags.add(
                    "SELF_REFERENCING_BOM"
                )

            if component_warehouse != warehouse:
                flags.add(
                    "COMPONENT_WAREHOUSE_MISMATCH"
                )

            ratio = (
                component_qty / output_qty
                if output_qty > 0
                else 0.0
            )

            key = (
                component_code,
                component_warehouse,
            )

            if key not in indexed_components:
                indexed_components[key] = {
                    "itemCode": component_code,

                    "itemName": row[
                        "ComponentItemName"
                    ],

                    "warehouse":
                        component_warehouse,

                    "inventoryUom": row.get(
                        "InventoryUom"
                    ),

                    "purchaseUom": row.get(
                        "PurchaseUom"
                    ),

                    "purchasePack": _number(
                        row.get("PurchasePack")
                    ),

                    "preferredVendor": row.get(
                        "PreferredVendor"
                    ),

                    "issueMethod": row.get(
                        "IssueMethod"
                    ),

                    "unitCost": _number(
                        row.get("UnitCost")
                    ),

                    "qtyPerFinishedUnit": 0.0,
                }

            indexed_components[key][
                "qtyPerFinishedUnit"
            ] += ratio

        result[parent_code] = {
            "parentItemCode": parent_code,

            "parentItemName": components[0][
                "ParentItemName"
            ],

            "outputQty": output_qty,

            "components": list(
                indexed_components.values()
            ),

            "isValid": not flags,

            "flags": sorted(flags),
        }

    return result


# ==================================================
# MATERIAL REQUIREMENTS - SINGLE LEVEL
# ==================================================

def calculate_material_requirements(
    item_code,
    production_qty,
    bom_index,
):
    production_qty = _number(production_qty)

    if (
        not math.isfinite(production_qty)
        or production_qty <= 0
    ):
        raise ValueError(
            "production_qty must be positive"
        )

    bom = bom_index.get(item_code)

    if not bom:
        return {
            "itemCode": item_code,
            "productionQty": production_qty,
            "status": "REVIEW_REQUIRED",
            "materials": [],
            "flags": ["MISSING_BOM"],
        }

    if not bom["isValid"]:
        return {
            "itemCode": item_code,
            "productionQty": production_qty,
            "status": "REVIEW_REQUIRED",
            "materials": [],
            "flags": bom["flags"],
        }

    materials = []

    for component in bom["components"]:
        required_qty = (
            production_qty
            * component["qtyPerFinishedUnit"]
        )

        materials.append({
            **component,
            "requiredQty": required_qty,
        })

    return {
        "itemCode": item_code,
        "productionQty": production_qty,
        "status": "VALID",
        "materials": materials,
        "flags": [],
    }


# ==================================================
# AGGREGATE MATERIAL REQUIREMENTS
# ==================================================

def aggregate_material_requirements(
    production_plans,
    bom_index,
):
    materials = {}

    plans = []
    blocked_plans = []

    for plan in production_plans:
        item_code = plan["itemCode"]

        production_qty = _number(
            plan["productionQty"]
        )

        if production_qty <= 0:
            continue

        requirement = (
            calculate_material_requirements(
                item_code,
                production_qty,
                bom_index,
            )
        )

        if requirement["status"] != "VALID":
            blocked_plans.append(requirement)
            continue

        plans.append(requirement)

        for component in requirement["materials"]:
            key = (
                component["itemCode"],
                component["warehouse"],
            )

            if key not in materials:
                materials[key] = {
                    "itemCode": component[
                        "itemCode"
                    ],

                    "itemName": component[
                        "itemName"
                    ],

                    "warehouse": component[
                        "warehouse"
                    ],

                    "inventoryUom": component[
                        "inventoryUom"
                    ],

                    "requiredQty": 0.0,

                    "sources": [],
                }

            material = materials[key]

            material["requiredQty"] += component[
                "requiredQty"
            ]

            material["sources"].append({
                "parentItemCode": item_code,

                "productionQty": production_qty,

                "requiredQty": component[
                    "requiredQty"
                ],
            })

    return {
        "plans": plans,

        "materials": list(
            materials.values()
        ),

        "blockedPlans": blocked_plans,

        "status": (
            "REVIEW_REQUIRED"
            if blocked_plans
            else "VALID"
        ),
    }