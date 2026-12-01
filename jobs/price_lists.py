from datetime import datetime

from jobs.base_sync import BaseSync


def sync():
    sync_engine = BaseSync()

    sap_query = """
    SELECT
        T0.[ListNum]  AS [list_num],
        T0.[ListName] AS [list_name]
    FROM OPLN T0
    """

    pg_query = """
    INSERT INTO "price_lists" (
        company_id,
        list_num,
        list_name,
        is_active,
        created_at,
        updated_at
    )
    VALUES %s
    ON CONFLICT (company_id, list_num)
    DO UPDATE SET
        list_name = EXCLUDED.list_name,
        is_active = EXCLUDED.is_active,
        updated_at = EXCLUDED.updated_at

    WHERE (
        price_lists.list_name,
        price_lists.is_active
    ) IS DISTINCT FROM (
        EXCLUDED.list_name,
        EXCLUDED.is_active
    );
    """

    def transform(rows):
        now = datetime.now()

        return [
            (
                sync_engine.company_id,
                row["list_num"],
                row["list_name"],
                True,
                now,
                now
            )
            for row in rows
        ]

    return sync_engine.execute_sync(
        "PRICE_LISTS",
        sap_query,
        pg_query,
        transform
    )