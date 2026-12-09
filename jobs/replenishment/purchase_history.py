from collections import defaultdict
from statistics import median, mean
from decimal import Decimal
from functools import reduce
from math import gcd

MIN_PURCHASE_QUANTITY_SAMPLES = 10

def analyze_purchase_quantities(rows):
    grouped = defaultdict(list)

    for row in rows:
        key = (
            row["ItemCode"],
            row["SupplierCode"],
        )

        grouped[key].append(row)

    results = {}

    for key, purchases in grouped.items():
        quantities = [
            Decimal(str(row["InventoryQty"]))
            for row in purchases
        ]

        conversions = [
            Decimal(str(row["UnitConversion"]))
            for row in purchases
        ]

        sample_count = len({
            row["DocEntry"]
            for row in purchases
        })

        unique_conversions = set(conversions)

        observed_multiple = None

        if all(
            qty == qty.to_integral_value()
            for qty in quantities
        ):
            observed_multiple = reduce(
                gcd,
                map(int, quantities),
            )

        stable_conversion = (
            len(unique_conversions) == 1
        )

        results[key] = {
            "itemCode": key[0],
            "supplierCode": key[1],
            "sampleCount": sample_count,
            "quantityBasis": "PO_LINE_INVENTORY_UOM",
            "lineCount": len(purchases),
            "minObservedQty": float(min(quantities)),
            "avgObservedQty": float(mean(quantities)),
            "medianObservedQty": float(median(quantities)),
            "maxObservedQty": float(max(quantities)),
            "observedOrderMultiple": observed_multiple,
            "unitConversions": sorted(
                float(value)
                for value in unique_conversions
            ),
            "stableConversion": stable_conversion,
            "wholePurchaseUnits": all(qty % conv == 0 for qty, conv in zip(quantities, conversions)) if all(conv > 0 for conv in conversions) else False,
            "suggestedOrderMultiple": (
                float(conversions[0])
                if (
                    sample_count >= MIN_PURCHASE_QUANTITY_SAMPLES
                    and stable_conversion
                    and all(
                        qty % conversions[0] == 0
                        for qty in quantities
                    )
                )
                else None
            ),
            "suggestedMOQ": None,
        }

    return results



def resolve_order_multiple(item, stored=None):
    """Runtime rounding reference, not a supplier MOQ or contractual multiple."""
    from math import isfinite, isclose
    from .config import ORDER_MULTIPLE_MIN_SUPPORTED_PO
    history = item.get("purchaseHistory") or {}
    pack = float(item.get("purchasePack") or 0)
    inv = str(item.get("inventoryUom") or "").strip().upper()
    buy = str(item.get("purchaseUom") or "").strip().upper()
    vendor = item.get("preferredVendor")
    samples = history.get("sampleCount", 0)
    conversions = history.get("unitConversions") or []
    source = None
    quality = "REVIEW_REQUIRED"
    candidate = None
    reason = None
    if not isfinite(pack) or pack <= 0 or not inv or not buy or not vendor:
        reason = "INVALID_PACK_MASTER"
    elif samples:
        if history.get("supplierCode") != vendor or len(conversions) != 1 or not isclose(conversions[0], pack, rel_tol=0, abs_tol=1e-8):
            reason = "CONVERSION_MISMATCH"
        elif not history.get("wholePurchaseUnits"):
            reason = "FRACTIONAL_PURCHASE_HISTORY"
        elif samples >= ORDER_MULTIPLE_MIN_SUPPORTED_PO:
            candidate = pack
            source = "HISTORICAL_VERIFIED" if samples >= MIN_PURCHASE_QUANTITY_SAMPLES else "SAP_PACK_SUPPORTED"
            quality = "HISTORICAL_MATCH" if samples >= MIN_PURCHASE_QUANTITY_SAMPLES else "LOW_SAMPLE"
    elif inv == buy and pack == 1:
        candidate = 1.0
        source = "SAP_BASE_UOM"
        reason = "UNVERIFIED_BASE_UOM"
    else:
        reason = "UNVERIFIED_PACK"
    return {"value": float(stored) if stored is not None else (candidate if quality != "REVIEW_REQUIRED" else None),
            "source": "STORED_POLICY" if stored is not None else source,
            "quality": "STORED_UNVERIFIED_PROVENANCE" if stored is not None else quality,
            "candidate": candidate, "reason": reason, "sampleCount": samples,
            "purchasePack": pack if isfinite(pack) else None}
