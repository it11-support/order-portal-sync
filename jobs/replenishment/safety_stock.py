"""Runtime protection-period safety calibration; no policy persistence."""
from math import ceil, isfinite
from .forecast import predict
from .config import (SAFETY_SERVICE_LEVEL, SAFETY_MIN_TRAIN_DAYS,
    SAFETY_MIN_BACKTEST_SAMPLES, SAFETY_MIN_POSITIVE_DEMAND_DAYS,
    SAFETY_MIN_DISJOINT_FOLDS, FORECAST_BACKTEST_MAX_WAPE,
    FORECAST_BACKTEST_MAX_ABS_BIAS)


def calibrate(values, method, daily, lead, review):
    result = {'source': 'PROTECTION_PERIOD_FORECAST_ERROR', 'quality': 'REVIEW_REQUIRED',
              'safetyDays': None, 'safetyStock': None}
    def reject(reason):
        result['reason'] = reason
        return result
    if lead is None or review is None or not daily or not isfinite(daily) or daily <= 0:
        return reject('MISSING_PROTECTION_PERIOD_OR_FORECAST')
    h = ceil(lead) + ceil(review)
    result['protectionDays'] = h
    if h < 1 or h > 365 or not all(isfinite(x) and x >= 0 for x in values):
        return reject('INVALID_HISTORY_OR_HORIZON')
    start = SAFETY_MIN_TRAIN_DAYS
    origins = list(range(start, len(values)-h+1))
    disjoint = list(range(start, len(values)-h+1, h))
    result.update(sampleCount=len(origins), disjointFolds=len(disjoint), overlapping=True,
                  selectionNotIndependentValidation=True, serviceLevel=SAFETY_SERVICE_LEVEL)
    if (len(origins) < SAFETY_MIN_BACKTEST_SAMPLES or len(disjoint) < SAFETY_MIN_DISJOINT_FOLDS
            or sum(x>0 for x in values[:start]) < SAFETY_MIN_POSITIVE_DEMAND_DAYS):
        return reject('INSUFFICIENT_BACKTEST_HISTORY')
    errors = []
    actuals = []
    for i in origins:
        actual = sum(values[i:i+h])
        actuals.append(actual)
        errors.append(actual - predict(values[:i], method)*h)
    # Accuracy on disjoint holdouts, not inflated by overlapping windows.
    ys = [actuals[i-start] for i in disjoint]
    es = [errors[i-start] for i in disjoint]
    total = sum(ys)
    if total <= 0 or sum(y>0 for y in ys) < SAFETY_MIN_DISJOINT_FOLDS:
        return reject('INSUFFICIENT_POSITIVE_HOLDOUTS')
    wape = sum(abs(e) for e in es)/total
    bias = -sum(es)/total
    result.update(wape=wape, bias=bias)
    if wape > FORECAST_BACKTEST_MAX_WAPE or abs(bias) > FORECAST_BACKTEST_MAX_ABS_BIAS:
        return reject('PROTECTION_PERIOD_FORECAST_FAILED')
    stock = max(0, sorted(errors)[ceil(len(errors)*SAFETY_SERVICE_LEVEL)-1])
    days = ceil(stock/daily*10000)/10000
    if not isfinite(days) or days > 365:
        return reject('SAFETY_OUTSIDE_POLICY_RANGE')
    result.update(quality='PROVISIONAL', safetyDays=days, safetyStock=stock, reason=None)
    return result
