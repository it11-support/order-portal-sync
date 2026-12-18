"""Shared, incremental SAP invoice extraction. No writes are made to SAP."""
import os
from datetime import datetime, timedelta
from decimal import Decimal

from jobs.base_sync import BaseSync

TABLES = {
    'sales_invoices': ('OINV', 'INV1'),
    'retur_invoices': ('ORIN', 'RIN1'),
}
COLUMNS = (
    'company_id', 'doc_entry', 'doc_num', 'line_num', 'doc_date',
    'card_code', 'card_name', 'item_code', 'description', 'quantity',
    'inventory_quantity', 'qty_kg', 'unit_msr', 'inventory_uom',
    'price_bef_disc', 'disc_line', 'disc_total', 'line_total', 'total_sales',
    'currency', 'canceled', 'base_type', 'base_entry', 'base_line',
    'dwh_created_at', 'dwh_updated_at', 'updated_at',
)

# Additional fields only for sales_invoices; the return table is unchanged.
SALES_DETAIL_COLUMNS = (
    'price_after_disc', 'price_after_vat', 'vat_group', 'vat_rate',
    'vat_amount',
)


def columns_for(target):
    if target not in TABLES:
        raise ValueError('Unknown invoice table')

    return COLUMNS + SALES_DETAIL_COLUMNS if target == 'sales_invoices' else COLUMNS


def extract_query(target, incremental=False):
    header, lines = TABLES[target]  # Identifiers come only from this allowlist.
    where = ''
    if incremental:
        # SAP timestamps may have only day precision. Re-read an overlap window.
        where = 'WHERE H.UpdateDate >= %s OR H.CreateDate >= %s'
    sales_detail_fields = ''
    if target == 'sales_invoices':
        sales_detail_fields = '''
            L.Price AS price_after_disc,
            L.PriceAfVAT AS price_after_vat,
            L.VatGroup AS vat_group,
            L.VatPrcnt AS vat_rate,
            L.VatSum AS vat_amount,
        '''
    return f'''
        SELECT H.DocEntry AS doc_entry, H.DocNum AS doc_num,
            L.LineNum AS line_num, H.DocDate AS doc_date,
            H.CardCode AS card_code, H.CardName AS card_name,
            L.ItemCode AS item_code, ISNULL(L.Dscription, '') AS description,
            L.Quantity AS quantity,
            CASE WHEN L.UseBaseUn = 'Y' THEN L.Quantity
                 ELSE L.Quantity * ISNULL(NULLIF(L.NumPerMsr, 0), 1)
            END AS inventory_quantity,
            L.unitMsr AS unit_msr, I.InvntryUom AS inventory_uom,
            L.PriceBefDi AS price_bef_disc, L.DiscPrcnt AS disc_line,
            H.DiscPrcnt AS disc_total, L.LineTotal AS line_total,
            {sales_detail_fields}
            L.Currency AS currency, H.CANCELED AS canceled,
            L.BaseType AS base_type, L.BaseEntry AS base_entry,
            L.BaseLine AS base_line, H.CreateDate AS dwh_created_at,
            H.UpdateDate AS dwh_updated_at
        FROM {header} H
        INNER JOIN {lines} L ON L.DocEntry = H.DocEntry
        LEFT JOIN OITM I ON I.ItemCode = L.ItemCode
        {where}
        ORDER BY H.DocEntry, L.LineNum
    '''


def nullable_decimal(value):
    return Decimal(str(value)) if value is not None else None


def transform(rows, company_id, target):
    columns = columns_for(target)
    now = datetime.now()
    data = []
    for source in rows:
        row = dict(source)
        row['company_id'] = company_id
        row['quantity'] = Decimal(str(row['quantity'] or 0))
        row['inventory_quantity'] = Decimal(str(row['inventory_quantity'] or 0))
        # Do not label PCS, boxes or litres as kilograms without a conversion.
        inventory_uom = (row['inventory_uom'] or '').strip().upper()
        sales_uom = (row['unit_msr'] or '').strip().upper()
        row['qty_kg'] = (row['inventory_quantity'] if inventory_uom in ('KG', 'KGS', 'KILOGRAM')
                         else row['quantity'] if sales_uom in ('KG', 'KGS', 'KILOGRAM') else None)
        # LineTotal is SAP local-currency net line value (already after line discount).
        # Allocate header percentage discount; exclude VAT, freight and rounding.
        line_total = Decimal(str(row['line_total'] or 0))
        discount = Decimal(str(row['disc_total'] or 0))
        row['total_sales'] = (line_total * (1 - discount / 100)).quantize(Decimal('0.000001'))
        if target == 'sales_invoices':
            # Preserve actual SAP tax values, including zero and NULL.
            for column in SALES_DETAIL_COLUMNS:
                if column != 'vat_group':
                    row[column] = nullable_decimal(row[column])

        row['updated_at'] = now
        data.append(tuple(row[column] for column in columns))
    return data


def upsert_query(target):
    columns = columns_for(target)

    keys = {'company_id', 'doc_entry', 'line_num'}

    update_columns = [
        column for column in columns
        if column not in keys
    ]

    compare_columns = [
        column for column in update_columns
        if column != 'updated_at'
    ]

    assignments = ', '.join(
        f'{column} = EXCLUDED.{column}'
        for column in update_columns
    )

    current = ', '.join(
        f'{target}.{column}'
        for column in compare_columns
    )

    incoming = ', '.join(
        f'EXCLUDED.{column}'
        for column in compare_columns
    )

    return f'''
        INSERT INTO {target} ({', '.join(columns)})
        VALUES %s

        ON CONFLICT (company_id, doc_entry, line_num)
        DO UPDATE SET {assignments}

        WHERE ({current})
        IS DISTINCT FROM ({incoming})
    '''


def sync_invoices(target, full=False):
    if target not in TABLES:
        raise ValueError('Unknown invoice table')

    engine = BaseSync()

    company = (
        os.getenv('SAP_COMPANY_ID')
        or engine.mssql_config['database']
    )

    if not company:
        raise ValueError(
            'MSSQL_DATABASE or SAP_COMPANY_ID is required'
        )

    batch_size = int(os.getenv('INVOICE_BATCH_SIZE', '2000'))
    overlap_days = int(os.getenv('INVOICE_OVERLAP_DAYS', '2'))

    if batch_size < 1 or batch_size > 10000 or overlap_days < 1:
        raise ValueError('Invalid invoice batch size or overlap days')

    source = None
    target_conn = None

    count = 0
    affected = 0

    try:
        target_conn = engine.connect_postgres(
            connect_timeout=15,
        )

        print(
            f'[{target}] PostgreSQL encoding: {target_conn.encoding}',
            flush=True,
        )

        with target_conn.cursor() as pg:
            pg.execute(
                'SELECT pg_try_advisory_xact_lock(hashtext(%s))',
                (f'{target}:{company}',),
            )

            if not pg.fetchone()[0]:
                print(
                    f'[{target}] Another sync is running; skipped.',
                    flush=True,
                )
                return 0

            pg.execute(
                '''
                SELECT source_watermark
                FROM sync_checkpoints
                WHERE job_name = %s
                  AND company_id = %s
                ''',
                (target, company),
            )

            checkpoint = pg.fetchone()

            lower = (
                checkpoint[0] - timedelta(days=overlap_days)
                if checkpoint and not full
                else None
            )

            source = engine.connect_mssql(
                login_timeout=15,
                timeout=180,
            )

            with source.cursor(as_dict=True) as sap:
                sap.execute('SELECT GETDATE() AS source_now')
                watermark = sap.fetchone()['source_now']

                query = extract_query(
                    target,
                    incremental=lower is not None,
                )

                if lower is None:
                    sap.execute(query)
                else:
                    sap.execute(
                        query,
                        (lower.date(), lower.date()),
                    )

                query_upsert = upsert_query(target)

                while True:
                    rows = sap.fetchmany(batch_size)

                    if not rows:
                        break

                    data = transform(rows, company, target)

                    affected += engine.upsert_batches(
                        pg,
                        query_upsert,
                        data,
                    )

                    count += len(rows)

                    print(
                        f'[{target}] Processed: {count}, '
                        f'Changed: {affected}',
                        flush=True,
                    )

            pg.execute(
                '''
                INSERT INTO sync_checkpoints (
                    job_name,
                    company_id,
                    source_watermark,
                    updated_at
                )
                VALUES (%s, %s, %s, NOW())

                ON CONFLICT (job_name, company_id)
                DO UPDATE SET
                    source_watermark = EXCLUDED.source_watermark,
                    updated_at = NOW()
                ''',
                (target, company, watermark),
            )

        # Invoice rows and checkpoint are committed together.
        target_conn.commit()

        mode = 'all-time' if lower is None else 'incremental'

        print(
            f'[{target}] Sync completed ({mode}). '
            f'Total: {count}, '
            f'Changed: {affected}, '
            f'Unchanged: {count - affected}',
            flush=True,
        )

        return affected

    except Exception:
        if target_conn:
            target_conn.rollback()

        raise

    finally:
        if source:
            source.close()

        if target_conn:
            target_conn.close()
