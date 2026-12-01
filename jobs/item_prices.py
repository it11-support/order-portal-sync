from datetime import datetime

from jobs.base_sync import BaseSync


def sync():
    sync_engine = BaseSync()

    sap_query = """
    SELECT
        T0.[PriceList] AS [list_num],
        T0.[ItemCode]  AS [item_code],
        T0.[Price]     AS [price],
        T0.[Currency]  AS [currency]
    FROM ITM1 T0
    """

    pg_query = """
    INSERT INTO "item_prices" (
        company_id,
        list_num,
        item_code,
        price,
        currency,
        created_at,
        updated_at
    )
    VALUES %s
    ON CONFLICT (company_id, list_num, item_code)
    DO UPDATE SET
        price = EXCLUDED.price,
        currency = EXCLUDED.currency,
        updated_at = EXCLUDED.updated_at

    WHERE (
        item_prices.price,
        item_prices.currency
    ) IS DISTINCT FROM (
        EXCLUDED.price,
        EXCLUDED.currency
    );
    """

    def transform(rows):
        now = datetime.now()

        return [
            (
                sync_engine.company_id,
                row["list_num"],
                row["item_code"],
                row["price"],
                row["currency"],
                now,
                now
            )
            for row in rows
        ]

    return sync_engine.execute_sync(
        "ITEM_PRICES",
        sap_query,
        pg_query,
        transform
    )