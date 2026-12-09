# Warehouse
WAREHOUSE_CODE = "01"

# Demand history
DEMAND_HISTORY_DAYS = 365
DEMAND_WINDOWS = (7, 30, 90, 365)

# Forecast
FORECAST_WEIGHTS = {
    7: 0.50,
    30: 0.30,
    90: 0.20,
}

# Planning
PLANNING_HORIZON_DAYS = 30

# ABC classification
ABC_A_THRESHOLD = 0.80
ABC_B_THRESHOLD = 0.95

# Demand pattern classification
ADI_THRESHOLD = 1.32
CV_SQUARED_THRESHOLD = 0.49

# Supplier lead time
MIN_LEAD_TIME_SAMPLES = 5
RELIABLE_LEAD_TIME_SAMPLES = 20

# Sales transactions
SALES_TRANSACTION_TYPES = (13, 15)
SALES_RETURN_TRANSACTION_TYPES = (14, 16)

# Purchase transactions
PURCHASE_TRANSACTION_TYPES = (18, 20)
PURCHASE_RETURN_TRANSACTION_TYPES = (19, 21)

# Production transactions
PRODUCTION_RECEIPT_TRANSACTION_TYPE = 59
PRODUCTION_ISSUE_TRANSACTION_TYPE = 60
PRODUCTION_ORDER_OBJECT_TYPE = 202


SAFETY_SERVICE_LEVEL = 0.95
# Rolling-origin backtest: disjoint 14-day holdouts, fixed parameters.
FORECAST_BACKTEST_HORIZON = 14
FORECAST_BACKTEST_MIN_TRAIN = 180
FORECAST_BACKTEST_MIN_FOLDS = 8
FORECAST_BACKTEST_MIN_POSITIVE = 10
FORECAST_BACKTEST_MAX_WAPE = 0.80
FORECAST_BACKTEST_MAX_ABS_BIAS = 0.30
FORECAST_ALPHA = 0.10
# Explicit approval only: these item codes may use recalculated empirical
# safety instead of their stored safetyDays when the forecast method changes.
FORECAST_AUTO_SAFETY_ITEM_CODES = frozenset()

# Minimum matching PO documents for provisional pack rounding.
ORDER_MULTIPLE_MIN_SUPPORTED_PO = 1

SUPPLIER_REVIEW_MIN_SAMPLES = 20
SUPPLIER_REVIEW_PERCENTILE = 0.75
ITEM_REVIEW_MIN_SAMPLES = 3
ITEM_REVIEW_MAX_CV = 0.30
MAX_AUTO_REVIEW_DAYS = 30

# V5: overlapping rolling origins; require separate disjoint evidence too.
SAFETY_MIN_TRAIN_DAYS = 180
SAFETY_MIN_BACKTEST_SAMPLES = 20
SAFETY_MIN_POSITIVE_DEMAND_DAYS = 10
SAFETY_MIN_DISJOINT_FOLDS = 4

# V5.1: operator-approved runtime uplift for legacy historical-sync notes.
# Explicit manual or unknown notes are not eligible.
ALLOW_LEGACY_SAFETY_UPLIFT = True
LEGACY_SAFETY_POLICY_NOTES = frozenset({"Awaiting historical policy calculation"})

# V6: candidate-only by default; explicit supplier approval enables runtime use.
LEAD_TIME_CANDIDATE_MIN_SAMPLES = 10
LEAD_TIME_APPROVED_SUPPLIERS = frozenset({'S000135','S000125','S000277','S000153','S002765','S000073','S000080','S000105','S000131','S002761','S000037','S000138','S000273','S002714'})

ALLOW_LEGACY_REVIEW_REDUCTION = True
SAFETY_EXTENDED_HISTORY_DAYS = 730

# Final runtime policy: annual demand stability screening.
EXTENDED_SAFETY_ENABLED = True
EXTENDED_SAFETY_MAX_DEMAND_CHANGE = 0.30
