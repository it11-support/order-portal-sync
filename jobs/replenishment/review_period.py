from collections import defaultdict
from datetime import date, datetime
from math import ceil
from statistics import mean, median, stdev
from .config import (SUPPLIER_REVIEW_MIN_SAMPLES, SUPPLIER_REVIEW_PERCENTILE,
                     ITEM_REVIEW_MIN_SAMPLES, ITEM_REVIEW_MAX_CV, MAX_AUTO_REVIEW_DAYS)


def analyze_cycles(rows, by_item=False):
    dates = defaultdict(set)
    for row in rows:
        vendor = row.get('SupplierCode')
        if not vendor:
            continue
        key = (row['ItemCode'], vendor) if by_item else vendor
        day = row['OrderDate']
        day = day.date() if isinstance(day, datetime) else day
        if not isinstance(day, date):
            day = date.fromisoformat(str(day)[:10])
        dates[key].add(day)
    result = {}
    for key, days in dates.items():
        ordered = sorted(days)
        gaps = sorted((b-a).days for a,b in zip(ordered, ordered[1:]))
        n = len(gaps)
        def percentile(p):
            return gaps[ceil(n*p)-1] if n else None
        result[key] = dict(orderDateCount=len(days), sampleCount=n,
            avgIntervalDays=mean(gaps) if n else None,
            medianIntervalDays=median(gaps) if n else None,
            p50IntervalDays=percentile(.5), p75IntervalDays=percentile(SUPPLIER_REVIEW_PERCENTILE),
            p90IntervalDays=percentile(.9),
            intervalCV=stdev(gaps)/mean(gaps) if n >= 2 else None)
    return result


def resolve_review_period(item, stored=None, lead_time=None):
    supplier = item.get('supplierOrderCycle') or {}
    history = item.get('itemPurchaseCycle') or {}
    candidate = None
    source = None
    # At least two distinct item PO dates with the current preferred vendor.
    if (item.get('preferredVendor') and history.get('orderDateCount', 0) >= 2
            and supplier.get('sampleCount', 0) >= SUPPLIER_REVIEW_MIN_SAMPLES
            and 1 <= (supplier.get('p75IntervalDays') or 0) <= MAX_AUTO_REVIEW_DAYS):
        candidate = supplier['p75IntervalDays']
        source = 'SUPPLIER_ORDER_CYCLE'
    elif (history.get('sampleCount', 0) >= ITEM_REVIEW_MIN_SAMPLES
          and history.get('intervalCV') is not None
          and history['intervalCV'] <= ITEM_REVIEW_MAX_CV
          and 1 <= (history.get('medianIntervalDays') or 0) <= MAX_AUTO_REVIEW_DAYS):
        candidate = ceil(history['medianIntervalDays'])
        source = 'ITEM_PO_INTERVAL'
    if candidate is not None and lead_time is not None and ceil(float(lead_time)) + candidate > 365:
        candidate, source = None, None
    return dict(value=stored if stored is not None else candidate,
                source='STORED_POLICY' if stored is not None else source,
                quality='STORED_UNVERIFIED_PROVENANCE' if stored is not None else ('PROVISIONAL' if candidate is not None else 'REVIEW_REQUIRED'),
                candidate=candidate, supplierOrderCycle=supplier or None, itemPurchaseCycle=history or None)
