import math

from .config import (
    MIN_LEAD_TIME_SAMPLES,
    RELIABLE_LEAD_TIME_SAMPLES,
)


MINUTES_PER_DAY = 1440
MINUTES_PER_HOUR = 60


def _number(value):
    return float(value) if value is not None else 0.0


def _to_hours(minutes):
    return round(
        _number(minutes) / MINUTES_PER_HOUR,
        2,
    )


def _to_days(minutes):
    return round(
        _number(minutes) / MINUTES_PER_DAY,
        4,
    )


def _percentage(value, total):
    if total <= 0:
        return 0.0

    return round(
        (_number(value) / total) * 100,
        2,
    )


def analyze_supplier_lead_time(row):
    sample_count = int(row["SampleCount"])

    avg_minutes = _number(
        row["AvgLeadTimeMinutes"]
    )

    p50_minutes = _number(
        row["P50LeadTimeMinutes"]
    )

    p90_minutes = _number(
        row["P90LeadTimeMinutes"]
    )

    p95_minutes = _number(
        row["P95LeadTimeMinutes"]
    )

    stddev_minutes = row["LeadTimeStdDevMinutes"]

    within_5_minutes = _percentage(
        row["Within5MinutesCount"],
        sample_count,
    )

    within_24_hours = _percentage(
        row["Within24HoursCount"],
        sample_count,
    )

    flags = []

    # Data quality
    if within_5_minutes >= 50:
        flags.append("POSSIBLE_LATE_PO_ENTRY")

    if sample_count < MIN_LEAD_TIME_SAMPLES:
        quality = "INSUFFICIENT_DATA"

    elif within_5_minutes >= 50:
        quality = "REVIEW_REQUIRED"

    elif sample_count < RELIABLE_LEAD_TIME_SAMPLES:
        quality = "LOW_SAMPLE"

    else:
        quality = "SUFFICIENT_DATA"

    # Provisional conservative lead time.
    # Do not recommend automatically for unreliable data.
    suggested_lead_time = None

    if quality == "SUFFICIENT_DATA":
        suggested_lead_time = max(
            1,
            math.ceil(
                p95_minutes / MINUTES_PER_DAY
            ),
        )

    return {
        "supplierCode": row["SupplierCode"],
        "supplierName": row["SupplierName"],

        "sampleCount": sample_count,

        "minLeadTimeHours": _to_hours(
            row["MinLeadTimeMinutes"]
        ),

        "avgLeadTimeHours": _to_hours(
            avg_minutes
        ),

        "p50LeadTimeHours": _to_hours(
            p50_minutes
        ),

        "p90LeadTimeHours": _to_hours(
            p90_minutes
        ),

        "p95LeadTimeHours": _to_hours(
            p95_minutes
        ),

        "maxLeadTimeHours": _to_hours(
            row["MaxLeadTimeMinutes"]
        ),

        "avgLeadTimeDays": _to_days(
            avg_minutes
        ),

        "p95LeadTimeDays": _to_days(
            p95_minutes
        ),

        "leadTimeStdDevDays": (
            _to_days(stddev_minutes)
            if stddev_minutes is not None
            else None
        ),

        "within5MinutesPercent": within_5_minutes,

        "within24HoursPercent": within_24_hours,

        "suggestedLeadTimeDays": suggested_lead_time,

        "dataQuality": quality,

        "flags": flags,
    }


def analyze_supplier_lead_times(rows):
    return {
        row["SupplierCode"]:
            analyze_supplier_lead_time(row)

        for row in rows
    }