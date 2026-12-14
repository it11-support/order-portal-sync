from .config import WAREHOUSE_CODE

INVENTORY_QUERY = """
DECLARE @Today DATE
SET @Today = CONVERT(DATE, GETDATE())

;WITH Sales AS (
    SELECT
        L.ItemCode,

        SUM(CASE
            WHEN H.DocDate >= DATEADD(DAY, -7, @Today)
            THEN L.Quantity * L.NumPerMsr
            ELSE 0
        END) AS sold_7,

        SUM(CASE
            WHEN H.DocDate >= DATEADD(DAY, -30, @Today)
            THEN L.Quantity * L.NumPerMsr
            ELSE 0
        END) AS sold_30,

        SUM(L.Quantity * L.NumPerMsr) AS sold_90,

        COUNT(DISTINCT H.DocEntry) AS invoice_count,
        COUNT(DISTINCT H.CardCode) AS customer_count,

        COUNT(DISTINCT CONVERT(DATE, H.DocDate))
            AS active_sales_days,

        MAX(H.DocDate) AS last_sale_date

    FROM OINV H

    INNER JOIN INV1 L
        ON H.DocEntry = L.DocEntry

    WHERE H.CANCELED = 'N'
        AND H.DocDate >= DATEADD(DAY, -90, @Today)
        AND H.DocDate < @Today
        AND L.WhsCode = %s
        AND L.Quantity > 0

    GROUP BY L.ItemCode
),
CustomerSales AS (
    SELECT
        L.ItemCode,
        H.CardCode,

        COUNT(DISTINCT H.DocEntry) AS invoice_count

    FROM OINV H

    INNER JOIN INV1 L
        ON H.DocEntry = L.DocEntry

    WHERE H.CANCELED = 'N'
        AND H.DocDate >= DATEADD(DAY, -90, @Today)
        AND H.DocDate < @Today
        AND L.WhsCode = %s
        AND L.Quantity > 0

    GROUP BY
        L.ItemCode,
        H.CardCode
),
RepeatCustomers AS (
    SELECT
        ItemCode,

        SUM(CASE
            WHEN invoice_count > 1 THEN 1
            ELSE 0
        END) AS repeat_customers

    FROM CustomerSales

    GROUP BY ItemCode
),
SalesOrders AS (
    SELECT
        L.ItemCode,

        MAX(H.DocDate) AS last_order_date,

        COUNT(DISTINCT H.DocEntry) AS order_count,

        COUNT(DISTINCT CONVERT(DATE, H.DocDate))
            AS active_order_days,

        SUM(L.Quantity * L.NumPerMsr)
            AS ordered_90,

        SUM(L.Quantity * L.NumPerMsr)
            / NULLIF(COUNT(DISTINCT H.DocEntry), 0)
            AS avg_order_qty

    FROM ORDR H

    INNER JOIN RDR1 L
        ON H.DocEntry = L.DocEntry

    WHERE H.CANCELED = 'N'
        AND H.DocDate >= DATEADD(DAY, -89, @Today)
        AND H.DocDate < DATEADD(DAY, 1, @Today)
        AND L.WhsCode = %s
        AND L.Quantity > 0

    GROUP BY L.ItemCode
)
 , DailySales AS (
    SELECT L.ItemCode, CONVERT(DATE,H.DocDate) AS sale_day,
           SUM(CAST(L.Quantity * L.NumPerMsr AS FLOAT)) AS qty
    FROM OINV H JOIN INV1 L ON H.DocEntry=L.DocEntry
    WHERE H.CANCELED='N' AND H.DocDate >= DATEADD(DAY,-90,@Today)
      AND H.DocDate < @Today AND L.WhsCode=%s AND L.Quantity>0
    GROUP BY L.ItemCode, CONVERT(DATE,H.DocDate)
), DemandMoments AS (
    SELECT ItemCode, SUM(qty * qty) AS sum_squared_daily
    FROM DailySales GROUP BY ItemCode
)
SELECT
    I.ItemCode AS item_code,
    I.ItemName AS item_name,
    I.ItmsGrpCod AS group_code,
    I.InvntryUom AS inventory_unit,

    I.LeadTime AS master_lead_time,
    ISNULL(DM.sum_squared_daily, 0) AS sum_squared_daily,
    -- Inventory
    ISNULL(W.OnHand, 0) AS on_hand,
    ISNULL(W.IsCommited, 0) AS committed,
    ISNULL(W.OnOrder, 0) AS incoming,

    -- Sales history
    ISNULL(S.sold_7, 0) AS sold_7,
    ISNULL(S.sold_30, 0) AS sold_30,
    ISNULL(S.sold_90, 0) AS sold_90,

    ISNULL(S.invoice_count, 0) AS invoice_count,
    ISNULL(S.customer_count, 0) AS customer_count,
    ISNULL(S.active_sales_days, 0) AS active_sales_days,

    S.last_sale_date,

    ISNULL(R.repeat_customers, 0) AS repeat_customers,

    DATEDIFF(DAY, S.last_sale_date, @Today)
        AS days_since_last_sale,

    -- Sales order activity
    SO.last_order_date,

    DATEDIFF(DAY, SO.last_order_date, @Today)
        AS days_since_last_order,

    ISNULL(SO.order_count, 0)
        AS order_count,

    ISNULL(SO.active_order_days, 0)
        AS active_order_days,

    ISNULL(SO.ordered_90, 0)
        AS ordered_90,

    ISNULL(SO.avg_order_qty, 0)
        AS avg_order_qty

FROM OITW W

INNER JOIN OITM I
    ON I.ItemCode = W.ItemCode

LEFT JOIN Sales S
    ON S.ItemCode = W.ItemCode

LEFT JOIN RepeatCustomers R
    ON R.ItemCode = W.ItemCode

LEFT JOIN SalesOrders SO
    ON SO.ItemCode = W.ItemCode

LEFT JOIN DemandMoments DM ON DM.ItemCode = W.ItemCode

WHERE W.WhsCode = %s
    AND I.InvntItem = 'Y'
    AND I.frozenFor = 'N'
"""


def fetch_inventory_data(connection) -> list[dict]:
    cursor = connection.cursor(as_dict=True)

    try:
        cursor.execute(
            INVENTORY_QUERY,
            (
                WAREHOUSE_CODE,
                WAREHOUSE_CODE,
                WAREHOUSE_CODE,
                WAREHOUSE_CODE,
                WAREHOUSE_CODE,
            ),
        )

        return cursor.fetchall()

    finally:
        cursor.close()