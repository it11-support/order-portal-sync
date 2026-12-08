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

    GROUP BY L.ItemCode, H.CardCode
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
)
SELECT
    I.ItemCode AS item_code,
    I.ItemName AS item_name,
    I.ItmsGrpCod AS group_code,
    I.InvntryUom AS inventory_unit,

    W.OnHand AS on_hand,
    W.IsCommited AS committed,
    W.OnOrder AS incoming,

    S.sold_7,
    S.sold_30,
    S.sold_90,
    S.invoice_count,
    S.customer_count,
    S.active_sales_days,
    S.last_sale_date,

    ISNULL(R.repeat_customers, 0) AS repeat_customers,

    DATEDIFF(DAY, S.last_sale_date, @Today)
        AS days_since_last_sale

FROM OITW W

INNER JOIN OITM I
    ON I.ItemCode = W.ItemCode

INNER JOIN Sales S
    ON S.ItemCode = W.ItemCode

LEFT JOIN RepeatCustomers R
    ON R.ItemCode = W.ItemCode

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
            ),
        )

        return cursor.fetchall()

    finally:
        cursor.close()