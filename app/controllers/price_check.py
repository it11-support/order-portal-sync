from decimal import Decimal, ROUND_HALF_UP
from fastapi import APIRouter, Query, HTTPException
from app.utils.db import get_db_connection

router = APIRouter(prefix="/api", tags=["Price Check"])

ZERO = Decimal("0")
HUNDRED = Decimal("100")

def round_rupiah(value):
    return int(
        value.quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP
        )
    )

def to_decimal(value):
    if value is None:
        return None

    return Decimal(str(value))


def round_price(value):
    return value.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )


@router.get("/price")
def check_price(
    cardcode: str = Query(...),
    itemcode: str = Query(...)
):
    conn = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(as_dict=True)

        cursor.execute("""
            SELECT
                PL.Price AS BasePrice,

                SP.Price AS SpecialPrice,
                SP.Discount AS SpecialDiscount,

                I.VatGourpSa AS ItemVatGroup,
                V.Rate AS ItemVatPercent,

                LI.InvoicePrice,
                LI.InvoiceBasePrice,
                LI.InvoiceDiscount,
                LI.InvoiceVatGroup,
                LI.InvoiceVatPercent,
                LI.InvoiceFinalPrice,
                LI.InvoiceNum,
                LI.InvoiceDate

            FROM OCRD C

            INNER JOIN OITM I
                ON I.ItemCode = %s

            LEFT JOIN ITM1 PL
                ON PL.ItemCode = I.ItemCode
                AND PL.PriceList = C.ListNum

            LEFT JOIN OSPP SP
                ON SP.CardCode = C.CardCode
                AND SP.ItemCode = I.ItemCode

            LEFT JOIN OVTG V
                ON V.Code = I.VatGourpSa

            OUTER APPLY (
                SELECT TOP 1
                    H.DocNum AS InvoiceNum,
                    H.DocDate AS InvoiceDate,

                    L.Price AS InvoicePrice,
                    L.PriceBefDi AS InvoiceBasePrice,
                    L.DiscPrcnt AS InvoiceDiscount,

                    L.VatGroup AS InvoiceVatGroup,
                    L.VatPrcnt AS InvoiceVatPercent,
                    L.PriceAfVAT AS InvoiceFinalPrice

                FROM OINV H

                INNER JOIN INV1 L
                    ON L.DocEntry = H.DocEntry

                WHERE H.CardCode = C.CardCode
                  AND L.ItemCode = I.ItemCode
                  AND H.CANCELED = 'N'
                  AND L.Quantity > 0

                ORDER BY
                    H.DocDate DESC,
                    H.DocEntry DESC,
                    L.LineNum DESC
            ) LI

            WHERE C.CardCode = %s

        """, (itemcode.strip(), cardcode.strip()))

        result = cursor.fetchone()

        if not result:
            raise HTTPException(
                status_code=404,
                detail="Customer or item not found"
            )

        base = to_decimal(result["BasePrice"])
        special = to_decimal(result["SpecialPrice"])
        invoice = to_decimal(result["InvoicePrice"])

        invoice_final = to_decimal(
            result["InvoiceFinalPrice"]
        )

        vat_group = result["ItemVatGroup"]
        vat_percent = to_decimal(
            result["ItemVatPercent"]
        )

        final_price = None

        # 1. Special price
        if special is not None and special > ZERO:
            price = special
            discount = (
                to_decimal(result["SpecialDiscount"]) or ZERO
            )
            source = "special"

        # 2. Last invoice
        elif invoice is not None and invoice > ZERO:
            price = invoice
            discount = (
                to_decimal(result["InvoiceDiscount"]) or ZERO
            )

            vat_group = result["InvoiceVatGroup"]
            vat_percent = to_decimal(
                result["InvoiceVatPercent"]
            )

            final_price = invoice_final
            source = "actual"

        # 3. Price list
        else:
            price = base
            discount = ZERO
            source = "pricelist"

        if price is None or price <= ZERO:
            raise HTTPException(
                status_code=404,
                detail="Price not available"
            )

        if vat_percent is None:
            raise HTTPException(
                status_code=422,
                detail="VAT configuration not available"
            )

        # Calculate only when not using actual invoice price
        if final_price is None:
            final_price = round_price(
                price * (1 + vat_percent / HUNDRED)
            )

        vat_amount = round_price(
            final_price - price
        )

        return {
            "base": float(base) if base is not None else None,
            "price": float(price),
            "discount": float(discount),

            "vatGroup": vat_group,
            "vatPercent": float(vat_percent),
            "vatAmount": float(vat_amount),
            "finalPrice": round_rupiah(final_price),

            "source": source,

            "lastInvoice": {
                "docNum": result["InvoiceNum"],
                "docDate": result["InvoiceDate"],
                "basePrice": (
                    float(result["InvoiceBasePrice"])
                    if result["InvoiceBasePrice"] is not None
                    else None
                ),
                "price": (
                    float(invoice)
                    if invoice is not None
                    else None
                ),
                "discount": (
                    float(result["InvoiceDiscount"])
                    if result["InvoiceDiscount"] is not None
                    else None
                ),
                "vatPercent": (
                    float(result["InvoiceVatPercent"])
                    if result["InvoiceVatPercent"] is not None
                    else None
                ),
                "finalPrice": (
                    round_rupiah(invoice_final)
                    if invoice_final is not None
                    else None
                )
            } if result["InvoiceNum"] is not None else None
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Database query failed"
        )

    finally:
        if conn is not None:
            conn.close()