WAREHOUSE_CODE = "01"

HISTORY_DAYS = 90

PRIORITY_PRODUCT_LIMIT = 100
DASHBOARD_ITEM_LIMIT = 5

CRITICAL_DAYS = 2
WARNING_DAYS = 7

VELOCITY_WEIGHTS = {
    "7": 0.50,
    "30": 0.30,
    "90": 0.20,
}

PRIORITY_WEIGHTS = {
    "customer_count": 0.35,
    "active_sales_days": 0.30,
    "invoice_count": 0.20,
    "recency": 0.10,
    "repeat_customer_ratio": 0.05,
}

# Provisional policy settings; validate against purchasing practice.
SERVICE_Z = 1.281551565545 # 90% cycle service under normal approximation
REVIEW_DAYS = 7
MIN_ACTIVE_DAYS = 10
