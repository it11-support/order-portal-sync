from datetime import datetime

from jobs.base_sync import BaseSync


def sync():
    sap_query = """
    SELECT
        T0.[ItemCode] AS item_code,
        T0.[ItemName] AS item_name,
        T0.[FrgnName] AS foreign_name,

        T0.[ItmsGrpCod] AS product_group_code,
        TB.[ItmsGrpNam] AS product_group_name,

        CASE
            WHEN T0.[QryGroup60] = 'Y' THEN 'DAIRY'
            WHEN T0.[QryGroup61] = 'Y' THEN 'CHEMICAL'
            WHEN T0.[QryGroup62] = 'Y' THEN 'TISSUE'
            WHEN T0.[QryGroup63] = 'Y' THEN 'SAUCE'
            WHEN T0.[QryGroup64] = 'Y' THEN 'BEVERAGE'
            ELSE 'OTHER'
        END AS product_category,

        CASE
            WHEN T0.[QryGroup59] = 'Y' THEN 'Y'
            ELSE 'N'
        END AS is_distributor,

        T0.[SalUnitMsr] AS sales_unit,
        T0.[NumInSale] AS sales_pack_size,
        T0.[SalUnitMsr] AS sales_pack_unit,
        T0.[CreateDate] AS launch_date,

        T0.[VatGourpSa] AS vat_group,
        VT.[Rate] AS vat_rate,

        CASE
            WHEN T0.[FrozenFor] = 'N'
             AND T0.[ValidFor] = 'Y'
             AND T0.[SellItem] = 'Y'
            THEN 'Y'
            ELSE 'N'
        END AS is_active

    FROM OITM T0

    LEFT JOIN OITB TB
        ON TB.[ItmsGrpCod] = T0.[ItmsGrpCod]

    LEFT JOIN OVTG VT
        ON VT.[Code] = T0.[VatGourpSa]

    WHERE
        T0.[SellItem] = 'Y'
        AND T0.[ItemName] IS NOT NULL
        AND LTRIM(RTRIM(T0.[ItemName])) <> ''
    """

    pg_query = """
    INSERT INTO products (
        item_code,
        item_name,
        foreign_name,
        product_group_code,
        product_group_name,
        product_category,
        is_distributor,
        sales_unit,
        sales_pack_size,
        sales_pack_unit,
        launch_date,
        vat_group,
        vat_rate,
        is_active,
        updated_at
    )
    VALUES %s

    ON CONFLICT (item_code)
    DO UPDATE SET
        item_name = EXCLUDED.item_name,
        foreign_name = EXCLUDED.foreign_name,
        product_group_code = EXCLUDED.product_group_code,
        product_group_name = EXCLUDED.product_group_name,
        product_category = EXCLUDED.product_category,
        is_distributor = EXCLUDED.is_distributor,
        sales_unit = EXCLUDED.sales_unit,
        sales_pack_size = EXCLUDED.sales_pack_size,
        sales_pack_unit = EXCLUDED.sales_pack_unit,
        launch_date = EXCLUDED.launch_date,
        vat_group = EXCLUDED.vat_group,
        vat_rate = EXCLUDED.vat_rate,
        is_active = EXCLUDED.is_active,
        updated_at = EXCLUDED.updated_at;
    """

    def transform(rows):
        now = datetime.now()

        data = []

        for row in rows:
            data.append((
                row["item_code"],              # 1
                row["item_name"],              # 2
                row["foreign_name"],           # 3
                row["product_group_code"],     # 4
                row["product_group_name"],     # 5
                row["product_category"],       # 6
                row["is_distributor"] == "Y",  # 7
                row["sales_unit"],             # 8
                row["sales_pack_size"],        # 9
                row["sales_pack_unit"],        # 10
                row["launch_date"],            # 11
                row["vat_group"],              # 12
                row["vat_rate"],               # 13
                row["is_active"] == "Y",       # 14
                now,                            # 15
            ))

        return data

    sync_engine = BaseSync()

    sync_engine.execute_sync(
        "PRODUCTS",
        sap_query,
        pg_query,
        transform
    )