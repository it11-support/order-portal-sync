from jobs.base_sync import BaseSync

def sync():
    sap_query = """
    SELECT 
        T0.[IndCode] AS [ind_code], 
        T0.[IndName] AS [ind_name],
        ISNULL(T0.[IndDesc], '') AS [ind_desc]
    FROM OOND T0
    """

    pg_query = """
    INSERT INTO "subgroups" (ind_code, ind_name, ind_desc) 
    VALUES %s
    ON CONFLICT (ind_code) DO UPDATE SET 
        ind_name = EXCLUDED.ind_name,
        ind_desc = EXCLUDED.ind_desc;
    """

    def transform(rows):
        data = []
        for row in rows:
            data.append((
                row['ind_code'],
                row['ind_name'],
                row['ind_desc']
            ))
        return data

    sync_engine = BaseSync()
    sync_engine.execute_sync("SUBGROUPS", sap_query, pg_query, transform)
