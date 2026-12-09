from .config import (
    WAREHOUSE_CODE,
    DEMAND_HISTORY_DAYS,
)


def _prepare_item_codes(item_codes):
    if isinstance(item_codes, str):
        raise ValueError("item_codes must be a list or tuple")

    codes = tuple(
        dict.fromkeys(
            code.strip()
            for code in item_codes
            if code and code.strip()
        )
    )

    if not codes:
        raise ValueError("item_codes cannot be empty")

    placeholders = ", ".join(["%s"] * len(codes))

    return codes, placeholders


def _fetch_all(conn, query, params):
    cursor = conn.cursor()

    try:
        cursor.execute(query, params)

        columns = [
            column[0]
            for column in cursor.description
        ]

        return [
            dict(zip(columns, row))
            for row in cursor.fetchall()
        ]

    finally:
        cursor.close()


# ==================================================
# ITEM MASTER & WAREHOUSE STOCK
# ==================================================

def fetch_items(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    query = f"""
        SELECT
            I.ItemCode,
            I.ItemName,
            I.ItmsGrpCod AS ItemGroupCode,
            I.CardCode AS PreferredVendor,

            I.InvntryUom AS InventoryUom,
            I.BuyUnitMsr AS PurchaseUom,
            I.NumInBuy AS PurchasePack,
            I.SalUnitMsr AS SalesUom,
            I.NumInSale AS SalesPack,

            I.AvgPrice AS UnitCost,
            I.LastPurPrc AS LastPurchasePrice,
            I.EvalSystem AS ValuationMethod,

            I.MinLevel AS SAPMinStock,
            I.MaxLevel AS SAPMaxStock,
            I.MinOrdrQty AS SAPMinOrderQty,
            I.OrdrMulti AS SAPOrderMultiple,
            I.LeadTime AS SAPLeadTime,
            I.PrcrmntMtd AS SAPProcurementMethod,

            W.WhsCode AS WarehouseCode,
            W.OnHand,
            W.IsCommited AS SAPCommitted,
            W.OnOrder AS SAPIncoming,

            W.OnHand - W.IsCommited
                AS SAPAvailable,

            CASE
                WHEN B.Code IS NOT NULL THEN 1
                ELSE 0
            END AS HasProductionBOM

        FROM OITM I

        INNER JOIN OITW W
            ON W.ItemCode = I.ItemCode
           AND W.WhsCode = %s

        LEFT JOIN OITT B
            ON B.Code = I.ItemCode
           AND B.TreeType = 'P'

        WHERE I.InvntItem = 'Y'
          AND I.validFor = 'Y'
          AND I.frozenFor = 'N'
          AND I.ItemCode IN ({placeholders})

        ORDER BY I.ItemCode
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, *codes),
    )


# ==================================================
# DAILY DEMAND HISTORY
# ==================================================

def fetch_demand(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
    history_days=DEMAND_HISTORY_DAYS,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    if not 1 <= history_days <= 730:
        raise ValueError("Invalid history_days")

    query = f"""
        SELECT
            M.ItemCode,
            CAST(M.DocDate AS DATE) AS DemandDate,

            SUM(
                CASE
                    WHEN M.TransType IN (13, 15)
                    THEN M.OutQty
                    ELSE 0
                END
            ) AS SalesDemand,

            SUM(
                CASE
                    WHEN M.TransType IN (59, 60)
                    THEN M.OutQty
                    ELSE 0
                END
            ) AS ProductionDemand,

            SUM(M.OutQty) AS TotalDemand

        FROM OINM M

        WHERE M.Warehouse = %s

          AND M.ItemCode IN ({placeholders})

          AND M.DocDate >= DATEADD(
              DAY,
              -%s,
              CAST(GETDATE() AS DATE)
          )

          AND M.DocDate < CAST(GETDATE() AS DATE)

          AND M.OutQty > 0

          AND (
              M.TransType IN (13, 15)

              OR (
                  M.TransType = 59

                  AND EXISTS (
                      SELECT 1
                      FROM OIGN H
                      INNER JOIN IGN1 L
                          ON L.DocEntry = H.DocEntry

                      WHERE H.DocEntry = M.CreatedBy
                        AND H.CANCELED = 'N'
                        AND L.BaseType = 202
                  )
              )

              OR (
                  M.TransType = 60

                  AND EXISTS (
                      SELECT 1
                      FROM OIGE H
                      INNER JOIN IGE1 L
                          ON L.DocEntry = H.DocEntry

                      WHERE H.DocEntry = M.CreatedBy
                        AND H.CANCELED = 'N'
                        AND L.BaseType = 202
                        AND L.ItemCode = M.ItemCode
                        AND L.WhsCode = M.Warehouse
                  )
              )
          )

        GROUP BY
            M.ItemCode,
            CAST(M.DocDate AS DATE)

        ORDER BY
            M.ItemCode,
            DemandDate
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, *codes, history_days),
    )


# ==================================================
# OUTSTANDING PURCHASE ORDERS
# ==================================================

def fetch_open_purchase_orders(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    query = f"""
        SELECT
            L.ItemCode,

            H.DocEntry,
            H.DocNum,
            L.LineNum,

            H.CardCode AS SupplierCode,
            H.CardName AS SupplierName,

            H.DocDate AS OrderDate,

            ISNULL(
                L.ShipDate,
                H.DocDueDate
            ) AS ExpectedDate,

            L.WhsCode AS WarehouseCode,

            L.Quantity AS OrderedQty,
            L.OpenQty,

            ISNULL(
                NULLIF(L.NumPerMsr, 0),
                1
            ) AS UnitConversion,

            L.OpenQty *
            ISNULL(
                NULLIF(L.NumPerMsr, 0),
                1
            ) AS IncomingQty,

            DATEDIFF(
                DAY,
                CAST(GETDATE() AS DATE),
                ISNULL(L.ShipDate, H.DocDueDate)
            ) AS DaysUntilArrival,

            CASE
                WHEN ISNULL(
                    L.ShipDate,
                    H.DocDueDate
                ) IS NULL
                    THEN 'UNKNOWN_ETA'

                WHEN ISNULL(
                    L.ShipDate,
                    H.DocDueDate
                ) < CAST(GETDATE() AS DATE)
                    THEN 'OVERDUE'

                WHEN ISNULL(
                    L.ShipDate,
                    H.DocDueDate
                ) = CAST(GETDATE() AS DATE)
                    THEN 'DUE_TODAY'

                ELSE 'EXPECTED'
            END AS ArrivalStatus

        FROM OPOR H

        INNER JOIN POR1 L
            ON L.DocEntry = H.DocEntry

        WHERE H.CANCELED = 'N'
          AND H.DocStatus = 'O'
          AND L.LineStatus = 'O'
          AND L.OpenQty > 0
          AND L.WhsCode = %s
          AND L.ItemCode IN ({placeholders})

        ORDER BY
            L.ItemCode,
            ExpectedDate,
            H.DocEntry,
            L.LineNum
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, *codes),
    )

# ==================================================
# OUTSTANDING SALES ORDERS
# ==================================================

def fetch_open_sales_orders(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    query = f"""
        SELECT
            L.ItemCode,

            H.DocEntry,
            H.DocNum,
            L.LineNum,

            H.CardCode AS CustomerCode,
            H.CardName AS CustomerName,

            H.DocDate AS OrderDate,

            ISNULL(
                L.ShipDate,
                H.DocDueDate
            ) AS RequiredDate,

            L.WhsCode AS WarehouseCode,

            L.Quantity AS OrderedQty,
            L.OpenQty,

            L.OpenQty *
            ISNULL(
                NULLIF(L.NumPerMsr, 0),
                1
            ) AS CommittedQty,

            DATEDIFF(
                DAY,
                CAST(GETDATE() AS DATE),
                ISNULL(L.ShipDate, H.DocDueDate)
            ) AS DaysUntilRequired

        FROM ORDR H

        INNER JOIN RDR1 L
            ON L.DocEntry = H.DocEntry

        WHERE H.CANCELED = 'N'
          AND H.DocStatus = 'O'
          AND L.LineStatus = 'O'
          AND L.OpenQty > 0
          AND L.WhsCode = %s
          AND L.ItemCode IN ({placeholders})

        ORDER BY
            L.ItemCode,
            RequiredDate,
            H.DocEntry,
            L.LineNum
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, *codes),
    )

# ==================================================
# OUTSTANDING PRODUCTION ORDERS
# ==================================================

def fetch_open_production_orders(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    query = f"""
        SELECT
            H.DocEntry,
            H.DocNum,
            H.ItemCode,

            H.Status AS ProductionStatus,
            H.Warehouse AS WarehouseCode,

            H.PostDate AS OrderDate,
            H.DueDate AS ExpectedDate,

            H.PlannedQty,
            H.CmpltQty AS CompletedQty,
            H.RjctQty AS RejectedQty,

            CASE
                WHEN H.PlannedQty
                     - H.CmpltQty
                     - H.RjctQty > 0

                THEN H.PlannedQty
                     - H.CmpltQty
                     - H.RjctQty

                ELSE 0
            END AS RemainingQty,

            DATEDIFF(
                DAY,
                H.PostDate,
                CAST(GETDATE() AS DATE)
            ) AS OrderAgeDays,

            DATEDIFF(
                DAY,
                CAST(GETDATE() AS DATE),
                H.DueDate
            ) AS DaysUntilArrival,

            CASE
                WHEN H.DueDate IS NULL
                    THEN 'UNKNOWN_ETA'

                WHEN H.DueDate < CAST(GETDATE() AS DATE)
                    THEN 'OVERDUE'

                WHEN H.Status = 'P'
                    THEN 'PLANNED'

                WHEN H.Status = 'R'
                    THEN 'RELEASED'

                ELSE 'REVIEW_REQUIRED'
            END AS ProductionState

        FROM OWOR H

        WHERE H.Status IN ('P', 'R')
          AND H.Warehouse = %s
          AND H.ItemCode IN ({placeholders})

        ORDER BY
            H.ItemCode,
            H.DueDate,
            H.DocEntry
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, *codes),
    )

# ==================================================
# PRODUCTION MATERIAL COMMITMENTS
# ==================================================

def fetch_production_commitments(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    query = f"""
        SELECT
            L.ItemCode,

            H.DocEntry,
            H.DocNum,
            H.ItemCode AS ParentItemCode,

            H.Status AS ProductionStatus,

            H.PostDate AS OrderDate,
            H.DueDate AS RequiredDate,

            L.wareHouse AS WarehouseCode,

            L.BaseQty,
            L.PlannedQty,
            L.IssuedQty,

            L.IssueType,

            CASE
                WHEN L.PlannedQty - L.IssuedQty > 0

                THEN L.PlannedQty - L.IssuedQty

                ELSE 0
            END AS CommittedQty,

            DATEDIFF(
                DAY,
                H.PostDate,
                CAST(GETDATE() AS DATE)
            ) AS OrderAgeDays,

            CASE
                WHEN H.DueDate IS NULL
                    THEN 'UNKNOWN_ETA'

                WHEN H.DueDate < CAST(GETDATE() AS DATE)
                    THEN 'OVERDUE'

                WHEN H.Status = 'P'
                    THEN 'PLANNED'

                ELSE 'RELEASED'
            END AS CommitmentState

        FROM OWOR H

        INNER JOIN WOR1 L
            ON L.DocEntry = H.DocEntry

        WHERE H.Status IN ('P', 'R')
          AND L.PlannedQty > L.IssuedQty
          AND L.wareHouse = %s
          AND L.ItemCode IN ({placeholders})

        ORDER BY
            L.ItemCode,
            H.DueDate,
            H.DocEntry
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, *codes),
    )

# ==================================================
# BILL OF MATERIALS
# ==================================================

def fetch_bom(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    query = f"""
        SELECT
            B.Code AS ParentItemCode,
            P.ItemName AS ParentItemName,

            B.TreeType,
            B.Qauntity AS OutputQty,

            L.Code AS ComponentItemCode,
            C.ItemName AS ComponentItemName,

            L.Quantity AS ComponentQty,

            CAST(
                L.Quantity /
                NULLIF(B.Qauntity, 0)
                AS DECIMAL(19, 8)
            ) AS QtyPerFinishedUnit,

            L.IssueMthd AS IssueMethod,
            L.Warehouse AS ComponentWarehouse,

            C.InvntryUom AS InventoryUom,
            C.BuyUnitMsr AS PurchaseUom,
            C.NumInBuy AS PurchasePack,

            C.CardCode AS PreferredVendor,
            C.AvgPrice AS UnitCost,

            W.OnHand AS ComponentOnHand,
            W.IsCommited AS ComponentCommitted,
            W.OnOrder AS ComponentIncoming,

            W.OnHand - W.IsCommited
                AS ComponentAvailable

        FROM OITT B

        INNER JOIN ITT1 L
            ON L.Father = B.Code

        INNER JOIN OITM P
            ON P.ItemCode = B.Code

        INNER JOIN OITM C
            ON C.ItemCode = L.Code

        LEFT JOIN OITW W
            ON W.ItemCode = C.ItemCode
           AND W.WhsCode = %s

        WHERE B.TreeType = 'P'
          AND B.Code IN ({placeholders})

        ORDER BY
            B.Code,
            L.Code
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, *codes),
    )


# ==================================================
# PROCUREMENT HISTORY
# ==================================================

def fetch_procurement_history(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
    history_days=DEMAND_HISTORY_DAYS,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    if not 1 <= history_days <= 365:
        raise ValueError("Invalid history_days")

    query = f"""
        ;WITH ReceiptHistory AS (
            SELECT
                M.ItemCode,
                M.InQty,
                M.DocDate,

                CASE
                    WHEN M.TransType IN (18, 20)
                        THEN 'PURCHASE'

                    WHEN M.TransType = 59
                         AND EXISTS (
                             SELECT 1
                             FROM OIGN H

                             INNER JOIN IGN1 L
                                 ON L.DocEntry = H.DocEntry

                             WHERE H.DocEntry = M.CreatedBy
                               AND H.CANCELED = 'N'
                               AND L.BaseType = 202
                               AND L.ItemCode = M.ItemCode
                               AND L.WhsCode = M.Warehouse
                         )
                        THEN 'PRODUCTION'

                    ELSE 'OTHER'
                END AS ReceiptType

            FROM OINM M

            WHERE M.Warehouse = %s
              AND M.ItemCode IN ({placeholders})

              AND M.DocDate >= DATEADD(
                  DAY,
                  -%s,
                  CAST(GETDATE() AS DATE)
              )

              AND M.DocDate < CAST(GETDATE() AS DATE)
              AND M.InQty > 0
              AND M.TransType IN (18, 20, 59)
        ),

        Summary AS (
            SELECT
                ItemCode,

                SUM(
                    CASE
                        WHEN ReceiptType = 'PURCHASE'
                        THEN InQty
                        ELSE 0
                    END
                ) AS PurchaseReceiptQty,

                SUM(
                    CASE
                        WHEN ReceiptType = 'PRODUCTION'
                        THEN InQty
                        ELSE 0
                    END
                ) AS ProductionReceiptQty,

                SUM(
                    CASE
                        WHEN ReceiptType = 'OTHER'
                        THEN InQty
                        ELSE 0
                    END
                ) AS OtherReceiptQty,

                MAX(
                    CASE
                        WHEN ReceiptType = 'PURCHASE'
                        THEN DocDate
                    END
                ) AS LastPurchaseDate,

                MAX(
                    CASE
                        WHEN ReceiptType = 'PRODUCTION'
                        THEN DocDate
                    END
                ) AS LastProductionDate

            FROM ReceiptHistory

            GROUP BY ItemCode
        )

        SELECT
            I.ItemCode,
            I.ItemName,

            I.PrcrmntMtd AS SAPProcurementMethod,

            ISNULL(S.PurchaseReceiptQty, 0)
                AS PurchaseReceiptQty,

            ISNULL(S.ProductionReceiptQty, 0)
                AS ProductionReceiptQty,

            ISNULL(S.OtherReceiptQty, 0)
                AS OtherReceiptQty,

            S.LastPurchaseDate,
            S.LastProductionDate,

            CASE
                WHEN S.PurchaseReceiptQty > 0
                 AND S.ProductionReceiptQty > 0
                    THEN 'HYBRID'

                WHEN S.PurchaseReceiptQty > 0
                    THEN 'PURCHASE'

                WHEN S.ProductionReceiptQty > 0
                    THEN 'PRODUCTION'

                ELSE 'REVIEW_REQUIRED'
            END AS ObservedProcurementMethod

        FROM OITM I

        LEFT JOIN Summary S
            ON S.ItemCode = I.ItemCode

        WHERE I.ItemCode IN ({placeholders})
          AND I.InvntItem = 'Y'
          AND I.validFor = 'Y'
          AND I.frozenFor = 'N'

        ORDER BY I.ItemCode
    """

    return _fetch_all(
        conn,
        query,
        (
            warehouse,
            *codes,
            history_days,
            *codes,
        ),
    )

# ==================================================
# SUPPLIER LEAD TIME HISTORY
# ==================================================

def fetch_supplier_lead_times(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
    history_days=DEMAND_HISTORY_DAYS,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    if not 1 <= history_days <= 365:
        raise ValueError("Invalid history_days")

    query = f"""
        ;WITH SelectedSuppliers AS (
            SELECT DISTINCT
                I.CardCode AS SupplierCode

            FROM OITM I

            WHERE I.ItemCode IN ({placeholders})
              AND I.CardCode IS NOT NULL
              AND I.CardCode <> ''
        ),

        PurchaseReceipts AS (
            SELECT
                P.DocEntry AS PurchaseDocEntry,
                P.CardCode AS SupplierCode,
                P.CardName AS SupplierName,

                DATEADD(
                    SECOND,
                    (P.CreateTS / 10000) * 3600
                    + ((P.CreateTS / 100) % 100) * 60
                    + (P.CreateTS % 100),
                    CAST(
                        CAST(P.CreateDate AS DATE)
                        AS DATETIME
                    )
                ) AS PurchaseCreatedAt,

                MIN(
                    DATEADD(
                        SECOND,
                        (G.CreateTS / 10000) * 3600
                        + ((G.CreateTS / 100) % 100) * 60
                        + (G.CreateTS % 100),
                        CAST(
                            CAST(G.CreateDate AS DATE)
                            AS DATETIME
                        )
                    )
                ) AS FirstReceiptCreatedAt

            FROM OPOR P

            INNER JOIN SelectedSuppliers S
                ON S.SupplierCode = P.CardCode

            INNER JOIN POR1 L
                ON L.DocEntry = P.DocEntry

            INNER JOIN PDN1 R
                ON R.BaseType = 22
               AND R.BaseEntry = L.DocEntry
               AND R.BaseLine = L.LineNum

            INNER JOIN OPDN G
                ON G.DocEntry = R.DocEntry

            WHERE P.CANCELED = 'N'
              AND G.CANCELED = 'N'

              AND L.WhsCode = %s
              AND R.WhsCode = L.WhsCode

              AND P.CreateDate >= DATEADD(
                  DAY,
                  -%s,
                  CAST(GETDATE() AS DATE)
              )

              AND P.CreateDate < CAST(GETDATE() AS DATE)

              AND P.CreateTS IS NOT NULL
              AND G.CreateTS IS NOT NULL

            GROUP BY
                P.DocEntry,
                P.CardCode,
                P.CardName,
                P.CreateDate,
                P.CreateTS
        ),

        LeadTimes AS (
            SELECT
                PurchaseDocEntry,
                SupplierCode,
                SupplierName,

                DATEDIFF(
                    MINUTE,
                    PurchaseCreatedAt,
                    FirstReceiptCreatedAt
                ) AS LeadTimeMinutes

            FROM PurchaseReceipts

            WHERE FirstReceiptCreatedAt
                  >= PurchaseCreatedAt
        ),

        Ranked AS (
            SELECT
                SupplierCode,
                SupplierName,
                PurchaseDocEntry,
                LeadTimeMinutes,

                ROW_NUMBER() OVER (
                    PARTITION BY SupplierCode
                    ORDER BY
                        LeadTimeMinutes,
                        PurchaseDocEntry
                ) AS RowNum,

                COUNT(*) OVER (
                    PARTITION BY SupplierCode
                ) AS SampleCount

            FROM LeadTimes
        )

        SELECT
            SupplierCode,

            MAX(SupplierName) AS SupplierName,

            COUNT(*) AS SampleCount,

            MIN(LeadTimeMinutes)
                AS MinLeadTimeMinutes,

            AVG(CAST(LeadTimeMinutes AS FLOAT))
                AS AvgLeadTimeMinutes,

            MAX(
                CASE
                    WHEN RowNum = CEILING(
                        SampleCount * 0.50
                    )
                    THEN LeadTimeMinutes
                END
            ) AS P50LeadTimeMinutes,

            MAX(
                CASE
                    WHEN RowNum = CEILING(
                        SampleCount * 0.90
                    )
                    THEN LeadTimeMinutes
                END
            ) AS P90LeadTimeMinutes,

            MAX(
                CASE
                    WHEN RowNum = CEILING(
                        SampleCount * 0.95
                    )
                    THEN LeadTimeMinutes
                END
            ) AS P95LeadTimeMinutes,

            MAX(LeadTimeMinutes)
                AS MaxLeadTimeMinutes,

            STDEV(CAST(LeadTimeMinutes AS FLOAT))
                AS LeadTimeStdDevMinutes,

            SUM(
                CASE
                    WHEN LeadTimeMinutes <= 5
                    THEN 1
                    ELSE 0
                END
            ) AS Within5MinutesCount,

            SUM(
                CASE
                    WHEN LeadTimeMinutes <= 1440
                    THEN 1
                    ELSE 0
                END
            ) AS Within24HoursCount

        FROM Ranked

        GROUP BY SupplierCode

        ORDER BY SupplierCode
    """

    return _fetch_all(
        conn,
        query,
        (
            *codes,
            warehouse,
            history_days,
        ),
    )

def fetch_purchase_order_history(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
    history_days=DEMAND_HISTORY_DAYS,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    query = f"""
        SELECT DISTINCT
            L.ItemCode,
            H.CardCode AS SupplierCode,
            CAST(H.DocDate AS DATE) AS OrderDate
        FROM OPOR H
        INNER JOIN POR1 L
            ON H.DocEntry = L.DocEntry
        WHERE H.CANCELED = 'N'
          AND L.WhsCode = %s
          AND L.Quantity > 0
          AND H.DocDate >= DATEADD(DAY, -%s, GETDATE())
          AND L.ItemCode IN ({placeholders})
        ORDER BY
            L.ItemCode,
            H.CardCode,
            OrderDate
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, history_days, *codes),
    )

def fetch_purchase_quantity_history(
    conn,
    item_codes,
    warehouse=WAREHOUSE_CODE,
    history_days=DEMAND_HISTORY_DAYS,
):
    codes, placeholders = _prepare_item_codes(item_codes)

    query = f"""
        SELECT
            L.ItemCode,
            H.CardCode AS SupplierCode,
            H.DocEntry,
            L.LineNum,
            L.Quantity AS PurchaseQty,
            L.NumPerMsr AS UnitConversion,
            L.Quantity * L.NumPerMsr AS InventoryQty

        FROM OPOR H

        INNER JOIN POR1 L
            ON H.DocEntry = L.DocEntry

        WHERE H.CANCELED = 'N'
          AND L.WhsCode = %s
          AND L.Quantity > 0
          AND L.NumPerMsr > 0
          AND H.DocDate >= DATEADD(DAY, -%s, GETDATE())
          AND L.ItemCode IN ({placeholders})

        ORDER BY
            L.ItemCode,
            H.CardCode,
            H.DocEntry,
            L.LineNum
    """

    return _fetch_all(
        conn,
        query,
        (warehouse, history_days, *codes),
    )

def fetch_supplier_order_dates(conn, warehouse=WAREHOUSE_CODE, history_days=DEMAND_HISTORY_DAYS):
    return _fetch_all(conn, """
        SELECT DISTINCT H.CardCode AS SupplierCode, CAST(H.DocDate AS DATE) AS OrderDate
        FROM OPOR H INNER JOIN POR1 L ON L.DocEntry = H.DocEntry
        WHERE H.CANCELED = 'N' AND L.WhsCode = %s AND L.Quantity > 0
          AND H.DocDate >= DATEADD(DAY, -%s, GETDATE())
          AND H.DocDate < DATEADD(DAY, 1, CAST(GETDATE() AS DATE))
    """, (warehouse, history_days))


def fetch_lead_time_completion_rows(conn, item_codes, warehouse=WAREHOUSE_CODE):
    codes, placeholders = _prepare_item_codes(item_codes)
    query = f"""
    ;WITH Vendors AS (
        SELECT DISTINCT CardCode FROM OITM WHERE ItemCode IN ({placeholders})
    ), Lines AS (
        SELECT P.DocEntry AS PODocEntry, P.CardCode AS SupplierCode, L.LineNum, L.ItemCode,
            L.Quantity * L.NumPerMsr AS OrderedInventoryQty,
            DATEADD(SECOND, (P.CreateTS / 10000)*3600 + ((P.CreateTS / 100) % 100)*60 + P.CreateTS % 100,
                CAST(CAST(P.CreateDate AS DATE) AS DATETIME)) AS CreatedAt
        FROM OPOR P JOIN POR1 L ON L.DocEntry=P.DocEntry JOIN Vendors V ON V.CardCode=P.CardCode
        WHERE P.CANCELED='N' AND L.WhsCode=%s AND L.Quantity>0
          AND P.CreateDate>=DATEADD(DAY,-365,CAST(GETDATE() AS DATE))
          AND P.CreateDate<CAST(GETDATE() AS DATE)
    ), Receipts AS (
        SELECT L.PODocEntry,L.LineNum,
            SUM(R.Quantity * R.NumPerMsr) AS ReceivedQty,
            MAX(DATEADD(SECOND,(G.CreateTS / 10000)*3600 + ((G.CreateTS / 100) % 100)*60 + G.CreateTS % 100,
                CAST(CAST(G.CreateDate AS DATE) AS DATETIME))) AS LastReceipt,
            MAX(CASE WHEN G.CreateTS IS NULL OR R.NumPerMsr IS NULL OR R.NumPerMsr<=0 OR G.CreateDate<L.CreatedAt AND CAST(G.CreateDate AS DATE)<CAST(L.CreatedAt AS DATE) THEN 1 ELSE 0 END) AS InvalidReceipt
        FROM Lines L JOIN PDN1 R ON R.BaseType=22 AND R.BaseEntry=L.PODocEntry AND R.BaseLine=L.LineNum
        JOIN OPDN G ON G.DocEntry=R.DocEntry
        WHERE G.CANCELED='N' AND R.WhsCode=%s AND R.Quantity>0
        GROUP BY L.PODocEntry,L.LineNum
    )
    SELECT L.PODocEntry,L.SupplierCode,L.ItemCode,
        DATEDIFF(MINUTE,L.CreatedAt,GETDATE()) AS AgeMinutes,
        CASE WHEN R.ReceivedQty>=L.OrderedInventoryQty-0.000001 THEN DATEDIFF(MINUTE,L.CreatedAt,R.LastReceipt) END AS CompletedMinutes,
        CASE WHEN L.OrderedInventoryQty IS NULL OR L.OrderedInventoryQty<=0 OR L.CreatedAt IS NULL OR R.LastReceipt<L.CreatedAt OR R.InvalidReceipt=1 THEN 1 ELSE 0 END AS InvalidReceipt
    FROM Lines L LEFT JOIN Receipts R ON R.PODocEntry=L.PODocEntry AND R.LineNum=L.LineNum
    """
    return _fetch_all(conn,query,(*codes,warehouse,warehouse))
