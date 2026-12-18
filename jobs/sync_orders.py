
from datetime import datetime

from psycopg2.extras import Json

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

        INV.DocEntry AS invoice_entry,
        INV.DocNum AS invoice_num,
        CONVERT(char(10), INV.DocDate, 23) AS invoice_date,
        INV.DocStatus AS invoice_status,
        INV.CANCELED AS invoice_canceled,
        INV.DocTotal AS invoice_total
    FROM ORDR SO
    LEFT JOIN (
        SELECT SOL.DocEntry AS order_entry, IL.DocEntry AS invoice_entry
        FROM RDR1 SOL
        INNER JOIN INV1 IL ON IL.BaseType = 17
            AND IL.BaseEntry = SOL.DocEntry AND IL.BaseLine = SOL.LineNum
        INNER JOIN OINV IH ON IH.DocEntry = IL.DocEntry AND IH.CANCELED = 'N'
        UNION
        SELECT SOL.DocEntry, IL.DocEntry
        FROM RDR1 SOL
        INNER JOIN DLN1 DL ON DL.BaseType = 17
            AND DL.BaseEntry = SOL.DocEntry AND DL.BaseLine = SOL.LineNum
        INNER JOIN ODLN DN ON DN.DocEntry = DL.DocEntry AND DN.CANCELED = 'N'
        INNER JOIN INV1 IL ON IL.BaseType = 15
            AND IL.BaseEntry = DL.DocEntry AND IL.BaseLine = DL.LineNum
        INNER JOIN OINV IH ON IH.DocEntry = IL.DocEntry AND IH.CANCELED = 'N'
    ) AS links ON links.order_entry = SO.DocEntry
    LEFT JOIN OINV INV ON INV.DocEntry = links.invoice_entry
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

        invoices = sap.invoices::jsonb,

        status = CASE
            WHEN sap.canceled = 'Y'
                THEN 'cancelled'
            WHEN pr.status = 'cancelled'
                THEN 'cancelled'
            WHEN sap.has_invoice = 1
                THEN 'invoiced'
            WHEN pr.status IN ('pending', 'processing', 'invoiced')
                THEN 'processing'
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
        invoices,
        synced_at
    )

    WHERE
        pr.id = sap.portal_ref
        AND pr.kind = 'order'
        AND pr.status IN ('pending', 'processing', 'invoiced', 'cancelled');
    """

    def transform(rows):
        now = datetime.now()
        grouped = {}
        for row in rows:
            ref = str(row["portal_ref"] or "").strip()
            if not ref:
                continue
            orders = grouped.setdefault(ref, {})
            order, invoices = orders.setdefault(row["doc_entry"], (row, {}))
            entry = row["invoice_entry"]
            if entry is not None:
                invoices[entry] = {
                    "docEntry": entry,
                    "docNum": row["invoice_num"],
                    "docDate": row["invoice_date"],
                    "docStatus": row["invoice_status"],
                    "canceled": row["invoice_canceled"],
                    "docTotal": float(row["invoice_total"]) if row["invoice_total"] is not None else None,
                }

        result = []
        skipped = 0
        for ref, orders in grouped.items():
            if len(orders) == 1:
                row, by_entry = next(iter(orders.values()))
            else:
                active = [pair for pair in orders.values()
                          if str(pair[0]["canceled"] or "").strip().upper() == "N"]
                if len(active) != 1:
                    skipped += 1
                    print(f"[SAP_ORDERS] WARNING: {ref}: {len(orders)} orders, "
                          f"{len(active)} active; skipped", flush=True)
                    continue
                row, by_entry = active[0]
                print(f"[SAP_ORDERS] WARNING: {ref}: selected active "
                      f"DocEntry {row['doc_entry']} from {len(orders)} orders", flush=True)

            invoices = [by_entry[key] for key in sorted(by_entry)]
            result.append((
                ref, row["doc_entry"], row["doc_num"], row["doc_status"],
                row["canceled"], int(bool(invoices)), Json(invoices), now,
            ))
        if skipped:
            print(f"[SAP_ORDERS] Skipped {skipped} ambiguous portal references", flush=True)
        return result

    return sync_engine.execute_sync(
        "SAP_ORDERS",
        sap_query,
        pg_query,
        transform
    )
