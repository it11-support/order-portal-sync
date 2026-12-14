from math import sqrt
from .config import SERVICE_Z, REVIEW_DAYS, MIN_ACTIVE_DAYS, HISTORY_DAYS


def apply_policy(item):
    available = item['available_stock']
    incoming = item['incoming']
    lead = float(item.get('master_lead_time') or 0)
    mean = item['avg_daily_90']
    moments = item.get('sum_squared_daily')
    result = dict(safety_stock=None, reorder_point=None, target_stock=None,
                  eligible_incoming=None, purchasing_action=None,
                  policy_status='INSUFFICIENT_DATA', policy_source=None)
    if not item['has_demand']:
        result.update(policy_status='NO_MOVEMENT', purchasing_action='HOLD_PURCHASE')
    elif lead > 0 and mean > 0 and moments is not None and item['active_sales_days'] >= MIN_ACTIVE_DAYS:
        variance = max(0, (float(moments) - HISTORY_DAYS * mean**2) / (HISTORY_DAYS - 1))
        safety = SERVICE_Z * sqrt(variance * lead)
        reorder = mean * lead + safety
        target = mean * (lead + REVIEW_DAYS) + SERVICE_Z * sqrt(variance * (lead + REVIEW_DAYS))
        result.update(safety_stock=safety, reorder_point=reorder, target_stock=target,
                      policy_source='SAP_MASTER_LEAD_TIME_PROVISIONAL',
                      eligible_incoming=0.0 if incoming <= 0 else None)
        if available > target:
            status, action = 'ABOVE_TARGET', 'HOLD_PURCHASE'
        elif incoming > 0:
            status, action = 'INCOMING_UNVERIFIED', 'VERIFY_INCOMING'
        elif available <= reorder:
            status, action = 'BELOW_REORDER_POINT', 'REVIEW_PURCHASE'
        else:
            status, action = 'WITHIN_TARGET', 'MONITOR'
        result.update(policy_status=status, purchasing_action=action)
    else:
        result['purchasing_action'] = 'VERIFY_POLICY_DATA'
    return {**item, **result}
