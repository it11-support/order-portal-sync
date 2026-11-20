
from jobs.base_sync import BaseSync


def sync():
    sync_engine = BaseSync()

    sap_query = """
    SELECT DISTINCT
        SO.U_PortalRef AS portal_ref
    FROM ORDR SO
    WHERE
        SO.U_PortalRef IS NOT NULL
        AND SO.U_PortalRef <> ''
        AND EXISTS (
            SELECT 1
            FROM RDR1 SOL
            INNER JOIN INV1 IL
                ON IL.BaseType = 17
                AND IL.BaseEntry = SOL.DocEntry
                AND IL.BaseLine = SOL.LineNum
            INNER JOIN OINV INV
                ON INV.DocEntry = IL.DocEntry
                AND INV.CANCELED = 'N'
            WHERE SOL.DocEntry = SO.DocEntry
        )
    UNION
    SELECT DISTINCT
        SO.U_PortalRef AS portal_ref
    FROM ORDR SO
    WHERE
        SO.U_PortalRef IS NOT NULL
        AND SO.U_PortalRef <> ''
        AND EXISTS (
            SELECT 1
            FROM RDR1 SOL
            INNER JOIN DLN1 DL
                ON DL.BaseType = 17
                AND DL.BaseEntry = SOL.DocEntry
                AND DL.BaseLine = SOL.LineNum
            INNER JOIN INV1 IL
                ON IL.BaseType = 15
                AND IL.BaseEntry = DL.DocEntry
                AND IL.BaseLine = DL.LineNum
            INNER JOIN OINV INV
                ON INV.DocEntry = IL.DocEntry
                AND INV.CANCELED = 'N'
            WHERE SOL.DocEntry = SO.DocEntry
        )
    """

    pg_query = """
    UPDATE "portal_requests" AS pr
    SET
        status = 'delivered',
        updated_at = NOW()
    FROM (VALUES %s) AS sap(portal_ref)
    WHERE
        pr.id = sap.portal_ref
        AND pr.status = 'processing';
    """

    def transform(rows):
        refs = {
            str(row["portal_ref"]).strip()
            for row in rows
            if row["portal_ref"]
        }

        return [(ref,) for ref in sorted(refs)]

    sync_engine.execute_sync(
        "INVOICED_ORDERS",
        sap_query,
        pg_query,
        transform
    )
