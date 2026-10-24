from jobs.base_sync import BaseSync


def sync():
    sap_query = """
    SELECT
        T0.[SlpCode]    AS [slp_code],
        T0.[SlpName]    AS [slp_name],
        T0.[Memo]       AS [memo],
        T0.[Commission] AS [commission],
        T0.[GroupCode]  AS [group_code],
        T0.[Locked]     AS [locked],
        T0.[DataSource] AS [data_source],
        T0.[UserSign]   AS [user_sign],
        T0.[EmpID]      AS [emp_id],
        T0.[Active]     AS [active]
    FROM OSLP T0
    """

    pg_query = """
    INSERT INTO "sales_persons" (
        slp_code,
        slp_name,
        memo,
        commission,
        group_code,
        locked,
        data_source,
        user_sign,
        emp_id,
        active,
        created_at,
        updated_at
    )
    VALUES %s
    ON CONFLICT (slp_code) DO UPDATE SET
        slp_name    = EXCLUDED.slp_name,
        memo        = EXCLUDED.memo,
        commission  = EXCLUDED.commission,
        group_code  = EXCLUDED.group_code,
        locked      = EXCLUDED.locked,
        data_source = EXCLUDED.data_source,
        user_sign   = EXCLUDED.user_sign,
        emp_id      = EXCLUDED.emp_id,
        active      = EXCLUDED.active,
        updated_at  = EXCLUDED.updated_at;
    """

    def transform(rows):
        from datetime import datetime

        now = datetime.now()

        data = []

        for row in rows:
            data.append((
                row["slp_code"],
                row["slp_name"],
                row["memo"],
                row["commission"],
                row["group_code"],
                row["locked"],
                row["data_source"],
                row["user_sign"],
                row["emp_id"],
                row["active"],
                now,
                now
            ))

        return data

    sync_engine = BaseSync()
    sync_engine.execute_sync(
        "SALES_PERSONS",
        sap_query,
        pg_query,
        transform
    )