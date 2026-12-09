"""Conservative completion-based lead time references; no policy writes."""
import math
from collections import defaultdict
from .config import LEAD_TIME_CANDIDATE_MIN_SAMPLES, LEAD_TIME_APPROVED_SUPPLIERS


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row['PODocEntry']].append(row)
    completed = []
    incomplete = []
    invalid = 0
    for lines in groups.values():
        if any(r['InvalidReceipt'] or r['AgeMinutes'] is None or r['AgeMinutes'] < 0 for r in lines):
            invalid += 1
        elif all(r['CompletedMinutes'] is not None and r['CompletedMinutes'] >= 0 for r in lines):
            completed.append(max(r['CompletedMinutes'] for r in lines))
        else:
            incomplete.append(max(r['AgeMinutes'] for r in lines))
    completed.sort()
    n = len(completed)
    candidate = max(1, math.ceil(completed[-1]/1440)) if n else None
    late = sum(x <= 5 for x in completed)/n if n else None
    overdue = sum(x > candidate*1440 for x in incomplete) if candidate else len(incomplete)
    reason = ('INSUFFICIENT_COMPLETED_PO' if n < LEAD_TIME_CANDIDATE_MIN_SAMPLES else
              'INVALID_RECEIPT_HISTORY' if invalid else 'POSSIBLE_LATE_PO_ENTRY' if late >= .5 else
              'OVERDUE_INCOMPLETE_PO' if overdue else 'OUTSIDE_POLICY_RANGE' if candidate > 365 else None)
    return dict(sampleCount=n, incompletePOCount=len(incomplete), invalidPOCount=invalid,
                overdueIncompletePOCount=overdue, within5MinutesPercent=round(late*100,2) if late is not None else None,
                candidateDays=candidate, p95Days=max(1, math.ceil(completed[math.ceil(n*.95)-1]/1440)) if n else None,
                quality='PROVISIONAL' if reason is None else 'REVIEW_REQUIRED', reason=reason)


def build_references(rows):
    suppliers, items = defaultdict(list), defaultdict(list)
    for r in rows:
        suppliers[r['SupplierCode']].append(r)
        items[(r['ItemCode'], r['SupplierCode'])].append(r)
    return ({k:summarize(v) for k,v in suppliers.items()}, {k:summarize(v) for k,v in items.items()})


def attach_reference(supplier, vendor, supplier_ref, item_ref):
    if supplier is None:
        return None
    result = dict(supplier)
    result['leadTimeReference'] = {'supplier':supplier_ref, 'item':item_ref}
    # Preserve all existing reliable estimates. Low sample uplift is runtime-only.
    if result.get('dataQuality') == 'LOW_SAMPLE' and supplier_ref and supplier_ref['quality'] == 'PROVISIONAL':
        candidate = supplier_ref['candidateDays']
        if item_ref and item_ref['quality'] == 'PROVISIONAL':
            candidate = max(candidate, item_ref['candidateDays'])
        result['leadTimeReference']['candidateDays'] = candidate
        if vendor in LEAD_TIME_APPROVED_SUPPLIERS:
            result['suggestedLeadTimeDays'] = candidate
            result['leadTimeSource'] = 'APPROVED_COMPLETION_HISTORY'
            result['runtimeLeadTimeApproved'] = True
    return result
