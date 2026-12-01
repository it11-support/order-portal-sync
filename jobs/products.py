from datetime import datetime

from jobs.base_sync import BaseSync


def sync():
    sap_query = """
    SELECT
        T0.[ItemCode] AS item_code,
        COALESCE(
            NULLIF(LTRIM(RTRIM(T0.[ItemName])), ''),
            T0.[ItemCode]
        ) AS item_name,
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

        T0.[InvntryUom] AS inventory_unit,
        T0.[SalUnitMsr] AS sales_unit,
        T0.[NumInSale] AS sales_pack_size,
        T0.[BuyUnitMsr] AS purchase_unit,
        T0.[NumInBuy] AS purchase_pack_size,

        T0.[CreateDate] AS launch_date,

        T0.[VatGourpSa] AS vat_group,
        VT.[Rate] AS vat_rate,

        CASE
            WHEN T0.[FrozenFor] = 'N'
            AND T0.[ValidFor] = 'Y'
            AND T0.[SellItem] = 'Y'
            AND T0.[ItemName] IS NOT NULL
            AND LTRIM(RTRIM(T0.[ItemName])) <> ''
            THEN 'Y'
            ELSE 'N'
        END AS is_active

    FROM OITM T0

    LEFT JOIN OITB TB
        ON TB.[ItmsGrpCod] = T0.[ItmsGrpCod]

    LEFT JOIN OVTG VT
        ON VT.[Code] = T0.[VatGourpSa]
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
        inventory_unit,
        sales_unit,
        sales_pack_size,
        purchase_unit,
        purchase_pack_size,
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
        inventory_unit = EXCLUDED.inventory_unit,
        sales_unit = EXCLUDED.sales_unit,
        sales_pack_size = EXCLUDED.sales_pack_size,
        purchase_unit = EXCLUDED.purchase_unit,
        purchase_pack_size = EXCLUDED.purchase_pack_size,
        launch_date = EXCLUDED.launch_date,
        vat_group = EXCLUDED.vat_group,
        vat_rate = EXCLUDED.vat_rate,
        is_active = EXCLUDED.is_active,
        updated_at = EXCLUDED.updated_at

        WHERE (
            products.item_name,
            products.foreign_name,
            products.product_group_code,
            products.product_group_name,
            products.product_category,
            products.is_distributor,
            products.inventory_unit,
            products.sales_unit,
            products.sales_pack_size,
            products.purchase_unit,
            products.purchase_pack_size,
            products.launch_date,
            products.vat_group,
            products.vat_rate,
            products.is_active
        ) IS DISTINCT FROM (
            EXCLUDED.item_name,
            EXCLUDED.foreign_name,
            EXCLUDED.product_group_code,
            EXCLUDED.product_group_name,
            EXCLUDED.product_category,
            EXCLUDED.is_distributor,
            EXCLUDED.inventory_unit,
            EXCLUDED.sales_unit,
            EXCLUDED.sales_pack_size,
            EXCLUDED.purchase_unit,
            EXCLUDED.purchase_pack_size,
            EXCLUDED.launch_date,
            EXCLUDED.vat_group,
            EXCLUDED.vat_rate,
            EXCLUDED.is_active
        );
    """

    def transform(rows):
        now = datetime.now()
        data = []

        for row in rows:
            data.append((
                row["item_code"],
                row["item_name"],
                row["foreign_name"],
                row["product_group_code"],
                row["product_group_name"],
                row["product_category"],
                row["is_distributor"] == "Y",
                row["inventory_unit"],
                row["sales_unit"],
                row["sales_pack_size"],
                row["purchase_unit"],
                row["purchase_pack_size"],
                row["launch_date"],
                row["vat_group"],
                row["vat_rate"],
                row["is_active"] == "Y",
                now,
            ))

        return data

    sync_engine = BaseSync()

    return sync_engine.execute_sync(
        "PRODUCTS",
        sap_query,
        pg_query,
        transform
    )