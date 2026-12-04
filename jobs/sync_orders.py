
from datetime import datetime

from jobs.base_sync import BaseSync


def sync():
    sync_engine = BaseSync()

    sap_query = """
    SELECT
        SO.U_PortalRef AS portal_ref,
        SO.DocEntry AS doc_entry,
        SO.DocNum AS doc_num,
        SO.DocStatus AS doc_status,
        SO.CANCELED AS canceled,

        CASE
            WHEN EXISTS (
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
            OR EXISTS (
                SELECT 1
                FROM RDR1 SOL
                INNER JOIN DLN1 DL
                    ON DL.BaseType = 17
                    AND DL.BaseEntry = SOL.DocEntry
                    AND DL.BaseLine = SOL.LineNum
                INNER JOIN ODLN DN
                    ON DN.DocEntry = DL.DocEntry
                    AND DN.CANCELED = 'N'
                INNER JOIN INV1 IL
                    ON IL.BaseType = 15
                    AND IL.BaseEntry = DL.DocEntry
                    AND IL.BaseLine = DL.LineNum
                INNER JOIN OINV INV
                    ON INV.DocEntry = IL.DocEntry
                    AND INV.CANCELED = 'N'
                WHERE SOL.DocEntry = SO.DocEntry
            )
            THEN 1
            ELSE 0
        END AS has_invoice

    FROM ORDR SO
    WHERE
        SO.U_PortalRef IS NOT NULL
        AND LTRIM(RTRIM(SO.U_PortalRef)) <> ''
    """

    pg_query = """
    UPDATE "portal_requests" AS pr
    SET
        sap_doc_entry = sap.doc_entry,
        sap_doc_num = sap.doc_num,
        sap_doc_status = sap.doc_status,
        sap_canceled = sap.canceled,
        sap_synced_at = sap.synced_at,

        status = CASE
            WHEN sap.canceled = 'Y'
                THEN 'cancelled'
            WHEN sap.has_invoice = 1
                AND pr.status = 'processing'
                THEN 'delivered'
            ELSE pr.status
        END,

        updated_at = sap.synced_at

    FROM (VALUES %s) AS sap(
        portal_ref,
        doc_entry,
        doc_num,
        doc_status,
        canceled,
        has_invoice,
        synced_at
    )

    WHERE
        pr.id = sap.portal_ref
        AND pr.kind = 'order'
        AND pr.status IN ('processing', 'delivered', 'cancelled');
    """

    def transform(rows):
        now = datetime.now()
        seen = set()
        result = []

        for row in rows:
            portal_ref = str(
                row["portal_ref"] or ""
            ).strip()

            if not portal_ref or portal_ref in seen:
                continue

            seen.add(portal_ref)

            result.append((
                portal_ref,
                row["doc_entry"],
                row["doc_num"],
                row["doc_status"],
                row["canceled"],
                int(row["has_invoice"]),
                now,
            ))

        return result

    return sync_engine.execute_sync(
        "SAP_ORDERS",
        sap_query,
        pg_query,
        transform
    )
