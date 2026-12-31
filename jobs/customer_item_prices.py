from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from jobs.base_sync import BaseSync


ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")


def to_decimal(value):
    if value is None:
        return None

    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def round_rupiah(value):
    if value is None:
        return None

    return value.quantize(
        ONE,
        rounding=ROUND_HALF_UP,
    )


def sync():
    sap_query = """
    WITH CustomerItems AS (
        SELECT
            H.CardCode,
            L.ItemCode
        FROM OINV H
        INNER JOIN INV1 L
            ON L.DocEntry = H.DocEntry
        WHERE H.CANCELED = 'N'
          AND L.Quantity > 0
          AND L.ItemCode IS NOT NULL

        UNION

        SELECT
            SP.CardCode,
            SP.ItemCode
        FROM OSPP SP
        WHERE SP.CardCode IS NOT NULL
          AND SP.ItemCode IS NOT NULL
    ),
    LatestInvoice AS (
        SELECT
            H.CardCode,
            L.ItemCode,
            H.DocNum,
            H.DocDate,
            H.DocCur AS InvoiceCurrency,
            L.Price AS InvoicePrice,
            L.PriceBefDi AS InvoiceBasePrice,
            L.DiscPrcnt AS InvoiceDiscount,
            L.PriceAfVAT AS InvoiceFinalPrice,
            L.VatGroup AS InvoiceVatGroup,
            L.VatPrcnt AS InvoiceVatRate,

            ROW_NUMBER() OVER (
                PARTITION BY H.CardCode, L.ItemCode
                ORDER BY
                    H.DocDate DESC,
                    H.DocEntry DESC,
                    L.LineNum DESC
            ) AS rn

        FROM OINV H
        INNER JOIN INV1 L
            ON L.DocEntry = H.DocEntry
        WHERE H.CANCELED = 'N'
          AND L.Quantity > 0
          AND L.ItemCode IS NOT NULL
    )
    SELECT
        CI.CardCode AS card_code,
        CI.ItemCode AS item_code,

        PL.Price AS base_price,
        PL.Currency AS base_currency,

        SP.Price AS special_price,
        SP.Currency AS special_currency,
        SP.Discount AS special_discount,

        I.VatGourpSa AS vat_group,
        VT.Rate AS vat_rate,

        LI.DocNum AS last_invoice_num,
        LI.DocDate AS last_invoice_date,
        LI.InvoiceCurrency AS last_invoice_currency,
        LI.InvoicePrice AS last_invoice_price,
        LI.InvoiceBasePrice AS last_invoice_base_price,
        LI.InvoiceDiscount AS last_invoice_discount,
        LI.InvoiceFinalPrice AS last_invoice_final_price,
        LI.InvoiceVatGroup AS last_invoice_vat_group,
        LI.InvoiceVatRate AS last_invoice_vat_rate

    FROM CustomerItems CI

    INNER JOIN OCRD C
        ON C.CardCode = CI.CardCode

    INNER JOIN OITM I
        ON I.ItemCode = CI.ItemCode

    LEFT JOIN OVTG VT
        ON VT.Code = I.VatGourpSa

    LEFT JOIN ITM1 PL
        ON PL.ItemCode = CI.ItemCode
       AND PL.PriceList = C.ListNum

    LEFT JOIN OSPP SP
        ON SP.CardCode = CI.CardCode
       AND SP.ItemCode = CI.ItemCode

    LEFT JOIN LatestInvoice LI
        ON LI.CardCode = CI.CardCode
       AND LI.ItemCode = CI.ItemCode
       AND LI.rn = 1
    """

    pg_query = """
    INSERT INTO customer_item_prices (
        customer_id,
        item_code,
        price,
        final_price,
        currency,
        vat_group,
        vat_rate,
        discount_applied,
        discount_source,
        last_invoice_discount,
        last_invoice_base_price,
        last_invoice_final_price,
        last_changed_at,
        source,
        last_invoice_price,
        last_invoice_date,
        last_invoice_num,
        last_purchased_at,
        updated_at
    )
    SELECT
        c.id,
        v.item_code,
        v.price,
        v.final_price,
        v.currency,
        v.vat_group,
        v.vat_rate,
        v.discount_applied,
        v.discount_source,
        v.last_invoice_discount,
        v.last_invoice_base_price,
        v.last_invoice_final_price,
        NOW(),
        v.source,
        v.last_invoice_price,
        v.last_invoice_date,
        v.last_invoice_num,
        v.last_invoice_date,
        NOW()

    FROM (VALUES %s) AS v (
        card_code,
        item_code,
        price,
        final_price,
        currency,
        vat_group,
        vat_rate,
        discount_applied,
        discount_source,
        last_invoice_discount,
        last_invoice_base_price,
        last_invoice_final_price,
        source,
        last_invoice_price,
        last_invoice_date,
        last_invoice_num
    )

    INNER JOIN customers c
        ON UPPER(BTRIM(c.card_code)) = v.card_code

    ON CONFLICT (customer_id, item_code)
    DO UPDATE SET

        last_changed_at = CASE
            WHEN customer_item_prices.price
                 IS DISTINCT FROM EXCLUDED.price

              OR customer_item_prices.final_price
                 IS DISTINCT FROM EXCLUDED.final_price

              OR customer_item_prices.vat_group
                 IS DISTINCT FROM EXCLUDED.vat_group

              OR customer_item_prices.vat_rate
                 IS DISTINCT FROM EXCLUDED.vat_rate

              OR customer_item_prices.currency
                 IS DISTINCT FROM EXCLUDED.currency

              OR customer_item_prices.discount_applied
                 IS DISTINCT FROM EXCLUDED.discount_applied

              OR customer_item_prices.discount_source
                 IS DISTINCT FROM EXCLUDED.discount_source

              OR customer_item_prices.source
                 IS DISTINCT FROM EXCLUDED.source

            THEN NOW()
            ELSE customer_item_prices.last_changed_at
        END,

        price = EXCLUDED.price,
        final_price = EXCLUDED.final_price,
        currency = EXCLUDED.currency,

        vat_group = EXCLUDED.vat_group,
        vat_rate = EXCLUDED.vat_rate,

        discount_applied = EXCLUDED.discount_applied,
        discount_source = EXCLUDED.discount_source,

        last_invoice_discount =
            EXCLUDED.last_invoice_discount,

        last_invoice_base_price =
            EXCLUDED.last_invoice_base_price,

        last_invoice_final_price =
            EXCLUDED.last_invoice_final_price,

        source = EXCLUDED.source,
        last_invoice_price = EXCLUDED.last_invoice_price,
        last_invoice_date = EXCLUDED.last_invoice_date,
        last_invoice_num = EXCLUDED.last_invoice_num,
        last_purchased_at = EXCLUDED.last_purchased_at,

        updated_at = NOW()

    WHERE
    customer_item_prices.price
        IS DISTINCT FROM EXCLUDED.price

    OR customer_item_prices.final_price
        IS DISTINCT FROM EXCLUDED.final_price

    OR customer_item_prices.currency
        IS DISTINCT FROM EXCLUDED.currency

    OR customer_item_prices.vat_group
        IS DISTINCT FROM EXCLUDED.vat_group

    OR customer_item_prices.vat_rate
        IS DISTINCT FROM EXCLUDED.vat_rate

    OR customer_item_prices.discount_applied
        IS DISTINCT FROM EXCLUDED.discount_applied

    OR customer_item_prices.discount_source
        IS DISTINCT FROM EXCLUDED.discount_source

    OR customer_item_prices.source
        IS DISTINCT FROM EXCLUDED.source

    OR customer_item_prices.last_invoice_discount
        IS DISTINCT FROM EXCLUDED.last_invoice_discount

    OR customer_item_prices.last_invoice_base_price
        IS DISTINCT FROM EXCLUDED.last_invoice_base_price

    OR customer_item_prices.last_invoice_final_price
        IS DISTINCT FROM EXCLUDED.last_invoice_final_price

    OR customer_item_prices.last_invoice_price
        IS DISTINCT FROM EXCLUDED.last_invoice_price

    OR customer_item_prices.last_invoice_date
        IS DISTINCT FROM EXCLUDED.last_invoice_date

    OR customer_item_prices.last_invoice_num
        IS DISTINCT FROM EXCLUDED.last_invoice_num

    OR customer_item_prices.last_purchased_at
        IS DISTINCT FROM EXCLUDED.last_purchased_at
    """

    def transform(rows):
        data = []

        for row in rows:
            card_code = str(
                row["card_code"] or ""
            ).strip().upper()

            item_code = str(
                row["item_code"] or ""
            ).strip()

            if not card_code or not item_code:
                continue

            base_price = to_decimal(row["base_price"])
            special_price = to_decimal(row["special_price"])
            invoice_price = to_decimal(row["last_invoice_price"])

            special_discount = to_decimal(
                row["special_discount"]
            )

            invoice_discount = to_decimal(
                row["last_invoice_discount"]
            )

            invoice_final_price = to_decimal(
                row["last_invoice_final_price"]
            )

            invoice_base_price = to_decimal(
                row["last_invoice_base_price"]
            )

            vat_group = row["vat_group"]
            vat_rate = to_decimal(row["vat_rate"])

            final_price = None
            discount_applied = ZERO
            discount_source = "none"

            # ========================================
            # 1. SPECIAL PRICE
            # ========================================
            if special_price is not None and special_price > ZERO:
                price = special_price

                currency = (
                    row["special_currency"]
                    or row["base_currency"]
                    or "IDR"
                )

                # Gunakan diskon asli dari OSPP.
                # Jangan menghitung ulang diskon.
                discount_applied = (
                    special_discount
                    if special_discount is not None
                    else ZERO
                )

                discount_source = "special"
                source = "special"

            # ========================================
            # 2. LAST INVOICE ACTUAL PRICE
            # ========================================
            elif invoice_price is not None and invoice_price > ZERO:
                # InvoicePrice sudah termasuk diskon.
                price = invoice_price

                currency = (
                    row["last_invoice_currency"]
                    or row["base_currency"]
                    or "IDR"
                )

                discount_applied = (
                    invoice_discount
                    if invoice_discount is not None
                    else ZERO
                )

                discount_source = (
                    "invoice"
                    if discount_applied != ZERO
                    else "none"
                )

                source = "actual"

                # Gunakan PPN asli dari invoice.
                vat_group = row["last_invoice_vat_group"]

                vat_rate = to_decimal(
                    row["last_invoice_vat_rate"]
                )

                # Gunakan harga final asli dari SAP.
                if (
                    invoice_final_price is not None
                    and invoice_final_price > ZERO
                ):
                    final_price = invoice_final_price

            # ========================================
            # 3. PRICELIST FALLBACK
            # ========================================
            elif base_price is not None and base_price > ZERO:
                price = base_price

                currency = row["base_currency"] or "IDR"

                # Jangan menerapkan diskon historis
                # terhadap pricelist.
                discount_applied = ZERO
                discount_source = "none"
                source = "pricelist"

            else:
                continue

            # ========================================
            # 4. VALIDATE PRICE
            # ========================================
            if price is None or price <= ZERO:
                continue

            currency = str(currency).strip().upper()

            if not currency:
                currency = "IDR"

            # ========================================
            # 5. FINAL PRICE INCLUDING VAT
            # ========================================
            if final_price is None:
                if vat_rate is not None and vat_rate >= ZERO:
                    final_price = price * (
                        ONE + vat_rate / HUNDRED
                    )

            # ========================================
            # 6. ROUND IDR PRICE
            # ========================================
            if (
                final_price is not None
                and currency in ("IDR", "RP")
            ):
                final_price = round_rupiah(final_price)

            invoice_currency = str(
                row["last_invoice_currency"] or ""
            ).strip().upper()

            if (
                invoice_final_price is not None
                and invoice_currency in ("IDR", "RP")
            ):
                invoice_final_price = round_rupiah(
                    invoice_final_price
                )

            # ========================================
            # 7. PREPARE UPSERT DATA
            # ========================================
            invoice_num = row["last_invoice_num"]

            data.append((
                card_code,
                item_code,
                price,
                final_price,
                currency,
                vat_group,
                vat_rate,
                discount_applied,
                discount_source,
                invoice_discount,
                invoice_base_price,
                invoice_final_price,
                source,
                invoice_price,
                row["last_invoice_date"],
                str(invoice_num)
                if invoice_num is not None
                else None,
            ))

        return data
    return BaseSync().execute_sync(
        "CUSTOMER_ITEM_PRICES",
        sap_query,
        pg_query,
        transform,
    )