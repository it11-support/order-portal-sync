"""Fixed-parameter rolling-origin evaluation; no future data in training."""
from math import isfinite
from .config import (
    FORECAST_WEIGHTS, FORECAST_ALPHA, FORECAST_BACKTEST_HORIZON,
    FORECAST_BACKTEST_MIN_TRAIN, FORECAST_BACKTEST_MIN_FOLDS,
    FORECAST_BACKTEST_MIN_POSITIVE, FORECAST_BACKTEST_MAX_WAPE,
    FORECAST_BACKTEST_MAX_ABS_BIAS,
)


def predict(values, method):
    if not values:
        return 0.0
    a = FORECAST_ALPHA
    if method == 'HISTORICAL_MEAN':
        return sum(values) / len(values)
    if method == 'WEIGHTED_MOVING_AVERAGE':
        return sum(w * sum(values[-n:]) / len(values[-n:])
                   for n, w in FORECAST_WEIGHTS.items()) / sum(FORECAST_WEIGHTS.values())
    if method == 'SES':
        level = values[0]
        for x in values[1:]:
            level += a * (x - level)
        return level
    first = next((i for i, x in enumerate(values) if x > 0), None)
    if first is None:
        return 0.0
    size = values[first]
    interval = first + 1
    probability = 1.0 / interval
    last = first
    for i in range(first + 1, len(values)):
        x = values[i]
        if method == 'TSB':
            probability += a * ((1.0 if x > 0 else 0.0) - probability)
        if x > 0:
            size += a * (x - size)
            interval += a * (i - last - interval)
            last = i
    if method == 'CROSTON_SBA':
        return (1 - a / 2) * size / interval
    if method == 'TSB':
        return probability * size
    raise ValueError(f'Unknown forecast method: {method}')


def evaluate(values, pattern):
    if not all(isfinite(x) and x >= 0 for x in values):
        raise ValueError('Invalid demand series')
    methods = ('HISTORICAL_MEAN', 'CROSTON_SBA', 'TSB') if pattern in ('LUMPY', 'INTERMITTENT') else ('WEIGHTED_MOVING_AVERAGE', 'SES')
    h = FORECAST_BACKTEST_HORIZON
    origins = list(range(FORECAST_BACKTEST_MIN_TRAIN, len(values)-h+1, h))
    actual = [sum(values[i:i+h]) for i in origins]
    total = sum(actual)
    metrics = {}
    for method in methods:
        predicted = [predict(values[:i], method)*h for i in origins]
        errors = [p-y for p,y in zip(predicted,actual)]
        metrics[method] = {'wape': sum(abs(e) for e in errors)/total if total else None,
                           'bias': sum(errors)/total if total else None}
    eligible = [m for m in methods if metrics[m]['wape'] is not None
                and metrics[m]['wape'] <= FORECAST_BACKTEST_MAX_WAPE
                and abs(metrics[m]['bias']) <= FORECAST_BACKTEST_MAX_ABS_BIAS]
    enough = (len(origins) >= FORECAST_BACKTEST_MIN_FOLDS and
              sum(x>0 for x in values[:FORECAST_BACKTEST_MIN_TRAIN]) >= FORECAST_BACKTEST_MIN_POSITIVE and
              sum(y>0 for y in actual) >= 4)
    selected = min(eligible, key=lambda m: metrics[m]['wape']) if enough and eligible else methods[0]
    return {'method': selected, 'dailyForecast': predict(values, selected),
            'quality': 'PROVISIONAL' if enough and eligible else 'REVIEW_REQUIRED',
            'backtest': {'horizonDays': h, 'folds': len(origins), 'positiveFolds': sum(y>0 for y in actual),
                         'actualTotal': total, 'metrics': metrics, 'passed': bool(enough and eligible),
                         'selectionNotIndependentValidation': True}}


def empirical_safety_days(values, forecast, lead, service_level):
    from math import ceil
    if not isfinite(forecast) or forecast <= 0 or not 1 <= lead <= len(values):
        return None
    if not all(isfinite(x) and x >= 0 for x in values):
        return None
    windows = sorted(sum(values[i:i+lead]) for i in range(len(values)-lead+1))
    if len(windows) < 30:
        return None
    q = windows[ceil(len(windows)*service_level)-1]
    days = max(0, q - forecast*lead)/forecast
    return round(days, 4) if days <= 365 else None
