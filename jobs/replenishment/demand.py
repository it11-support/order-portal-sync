import math
from .forecast import evaluate

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import mean, stdev

from .config import (
    DEMAND_HISTORY_DAYS,
    DEMAND_WINDOWS,
    FORECAST_WEIGHTS,
    ADI_THRESHOLD,
    CV_SQUARED_THRESHOLD,
)


def _number(value):
    return float(value) if value is not None else 0.0


def _to_date(value):
    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    return date.fromisoformat(str(value)[:10])


# ==================================================
# DAILY DEMAND SERIES
# ==================================================

def build_daily_series(
    rows,
    end_date,
    history_days=DEMAND_HISTORY_DAYS,
):
    end_date = _to_date(end_date)

    if history_days <= 0:
        raise ValueError("Invalid history_days")

    start_date = end_date - timedelta(
        days=history_days
    )

    daily = defaultdict(
        lambda: {
            "sales": 0.0,
            "production": 0.0,
        }
    )

    for row in rows:
        demand_date = _to_date(
            row["DemandDate"]
        )

        if not start_date <= demand_date < end_date:
            continue

        daily[demand_date]["sales"] += _number(
            row["SalesDemand"]
        )

        daily[demand_date]["production"] += _number(
            row["ProductionDemand"]
        )

    series = []

    for offset in range(history_days):
        current_date = start_date + timedelta(
            days=offset
        )

        sales = daily[current_date]["sales"]

        production = daily[current_date]["production"]

        series.append({
            "date": current_date,
            "sales": sales,
            "production": production,
            "total": sales + production,
        })

    return series


# ==================================================
# DEMAND WINDOW
# ==================================================

def calculate_demand_windows(series):
    result = {}

    for days in DEMAND_WINDOWS:
        window = series[-days:]

        sales = sum(
            row["sales"]
            for row in window
        )

        production = sum(
            row["production"]
            for row in window
        )

        total = sales + production

        actual_days = len(window)

        result[days] = {
            "days": actual_days,
            "salesDemand": sales,
            "productionDemand": production,
            "totalDemand": total,
            "avgDailyDemand": (
                total / actual_days
                if actual_days > 0
                else 0.0
            ),
        }

    return result


# ==================================================
# DEMAND PATTERN
# ==================================================

def classify_demand_pattern(adi, cv_squared, demand_days):
    if demand_days == 0:
        return "NO_DEMAND"

    if demand_days < 2:
        return "INSUFFICIENT_DATA"

    if adi is None or cv_squared is None:
        return "INSUFFICIENT_DATA"

    if adi < ADI_THRESHOLD:
        if cv_squared < CV_SQUARED_THRESHOLD:
            return "SMOOTH"

        return "ERRATIC"

    if cv_squared < CV_SQUARED_THRESHOLD:
        return "INTERMITTENT"

    return "LUMPY"


# ==================================================
# DEMAND STATISTICS
# ==================================================

def calculate_demand_statistics(series):
    values = [
        row["total"]
        for row in series
    ]

    positive_values = [
        value
        for value in values
        if value > 0
    ]

    total_days = len(values)

    demand_days = len(positive_values)

    zero_demand_days = total_days - demand_days

    total_demand = sum(values)

    avg_daily = (
        mean(values)
        if values
        else 0.0
    )

    daily_stddev = (
        stdev(values)
        if total_days > 1
        else None
    )

    avg_positive = (
        mean(positive_values)
        if positive_values
        else None
    )

    positive_stddev = (
        stdev(positive_values)
        if demand_days > 1
        else None
    )

    adi = (
        total_days / demand_days
        if demand_days > 0
        else None
    )

    cv_squared = (
        (positive_stddev / avg_positive) ** 2
        if positive_stddev is not None
        and avg_positive is not None
        and avg_positive > 0
        else None
    )

    last_demand_date = next(
        (
            row["date"]
            for row in reversed(series)
            if row["total"] > 0
        ),
        None,
    )

    pattern = classify_demand_pattern(
        adi,
        cv_squared,
        demand_days,
    )

    return {
        "historyDays": total_days,

        "demandDays": demand_days,
        "zeroDemandDays": zero_demand_days,

        "totalDemand": total_demand,

        "avgDailyDemand": avg_daily,
        "dailyDemandStdDev": daily_stddev,

        "avgPositiveDemand": avg_positive,
        "positiveDemandStdDev": positive_stddev,

        "adi": adi,
        "cvSquared": cv_squared,

        "maxDailyDemand": max(values, default=0.0),

        "lastDemandDate": last_demand_date,

        "demandFrequency": (
            demand_days / total_days
            if total_days > 0
            else 0.0
        ),

        "demandPattern": pattern,
    }


# ==================================================
# WEIGHTED MOVING AVERAGE
# ==================================================

def calculate_weighted_forecast(windows):
    weighted_demand = 0.0
    total_weight = 0.0

    for days, weight in FORECAST_WEIGHTS.items():
        window = windows.get(days)

        if not window:
            continue

        if window["days"] < days:
            continue

        weighted_demand += (
            window["avgDailyDemand"] * weight
        )

        total_weight += weight

    if total_weight <= 0:
        return None

    return weighted_demand / total_weight


# ==================================================
# DEMAND TREND
# ==================================================

def calculate_demand_trend(windows):
    avg_7 = windows[7]["avgDailyDemand"]
    avg_30 = windows[30]["avgDailyDemand"]
    avg_90 = windows[90]["avgDailyDemand"]
    avg_365 = windows[365]["avgDailyDemand"]

    def growth(current, baseline):
        if baseline <= 0:
            return None

        return (
            (current - baseline) / baseline
        ) * 100

    return {
        "growth7vs30": growth(avg_7, avg_30),
        "growth30vs90": growth(avg_30, avg_90),
        "growth30vs365": growth(avg_30, avg_365),
    }


# ==================================================
# FORECAST SELECTION
# ==================================================

def calculate_forecast(windows, statistics, series=None):
    pattern = statistics["demandPattern"]

    if pattern == "NO_DEMAND":
        return {
            "method": "NONE",
            "dailyForecast": 0.0,
            "quality": "NO_DEMAND",
        }

    if pattern == "INSUFFICIENT_DATA":
        return {
            "method": "NONE",
            "dailyForecast": None,
            "quality": "REVIEW_REQUIRED",
        }

    if series is not None and pattern in ("ERRATIC", "INTERMITTENT", "LUMPY"):
        return evaluate([float(row["total"]) for row in series], pattern)

    if pattern in ("SMOOTH", "ERRATIC"):
        forecast = calculate_weighted_forecast(
            windows
        )

        return {
            "method": "WEIGHTED_MOVING_AVERAGE",
            "dailyForecast": forecast,
            "quality": (
                "PROVISIONAL"
                if forecast is not None
                else "REVIEW_REQUIRED"
            ),
        }

    # Temporary baseline for intermittent
    # and lumpy demand.
    #
    # Croston / SBA / TSB will be evaluated
    # through forecast backtesting.

    return {
        "method": "HISTORICAL_MEAN",
        "dailyForecast": statistics[
            "avgDailyDemand"
        ],
        "quality": "REVIEW_REQUIRED",
    }


# ==================================================
# SINGLE ITEM DEMAND ANALYSIS
# ==================================================

def analyze_item_demand(
    item_code,
    rows,
    end_date,
    history_days=DEMAND_HISTORY_DAYS,
):
    end_date = _to_date(end_date)

    series = build_daily_series(
        rows,
        end_date,
        history_days,
    )

    windows = calculate_demand_windows(series)

    statistics = calculate_demand_statistics(
        series
    )

    trend = calculate_demand_trend(windows)

    forecast = calculate_forecast(
        windows,
        statistics,
        series,
    )

    last_demand_date = statistics[
        "lastDemandDate"
    ]

    days_since_last_demand = (
        (end_date - last_demand_date).days
        if last_demand_date is not None
        else None
    )

    flags = []

    if statistics["demandDays"] < 2:
        flags.append("LOW_DEMAND_SAMPLE")

    if statistics["demandPattern"] in (
        "INTERMITTENT",
        "LUMPY",
    ):
        flags.append("IRREGULAR_DEMAND")

    if (
        windows[30]["totalDemand"] == 0
        and windows[365]["totalDemand"] > 0
    ):
        flags.append("NO_RECENT_DEMAND")

    if (
        trend["growth30vs365"] is not None
        and trend["growth30vs365"] > 50
    ):
        flags.append("DEMAND_ACCELERATION")

    return {
        "itemCode": item_code,

        "demand7": windows[7]["totalDemand"],
        "demand30": windows[30]["totalDemand"],
        "demand90": windows[90]["totalDemand"],
        "demand365": windows[365]["totalDemand"],

        "salesDemand365": windows[365][
            "salesDemand"
        ],

        "productionDemand365": windows[365][
            "productionDemand"
        ],

        "velocity7": windows[7]["avgDailyDemand"],
        "velocity30": windows[30]["avgDailyDemand"],
        "velocity90": windows[90]["avgDailyDemand"],
        "velocity365": windows[365]["avgDailyDemand"],

        **statistics,

        "daysSinceLastDemand": days_since_last_demand,

        "trend": trend,

        "forecast": forecast,

        "flags": flags,
    }


# ==================================================
# MULTIPLE ITEM DEMAND ANALYSIS
# ==================================================

def analyze_demand(
    item_codes,
    rows,
    end_date,
    history_days=DEMAND_HISTORY_DAYS,
):
    if history_days != DEMAND_HISTORY_DAYS:
        raise ValueError(
            "Demand analysis requires 365 days of history"
        )

    if isinstance(item_codes, str):
        raise ValueError(
            "item_codes must be a list or tuple"
        )

    codes = tuple(dict.fromkeys(item_codes))

    if not codes:
        raise ValueError(
            "item_codes cannot be empty"
        )

    grouped = defaultdict(list)

    for row in rows:
        grouped[row["ItemCode"]].append(row)

    return {
        item_code: analyze_item_demand(
            item_code=item_code,
            rows=grouped[item_code],
            end_date=end_date,
            history_days=history_days,
        )

        for item_code in codes
    }