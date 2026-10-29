from decimal import Decimal
from fastapi import APIRouter, Query, HTTPException
from app.utils.db import get_db_connection

router = APIRouter(prefix="/api", tags=["Price Check"])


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
                LI.InvoicePrice,
                LI.InvoiceDiscount

            FROM OCRD C

            INNER JOIN OITM I
                ON I.ItemCode = %s

            LEFT JOIN ITM1 PL
                ON PL.ItemCode = I.ItemCode
                AND PL.PriceList = C.ListNum

            LEFT JOIN OSPP SP
                ON SP.CardCode = C.CardCode
                AND SP.ItemCode = I.ItemCode

            OUTER APPLY (
                SELECT TOP 1
                    L.Price AS InvoicePrice,
                    L.DiscPrcnt AS InvoiceDiscount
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
        """, (itemcode, cardcode))

        result = cursor.fetchone()

        if not result:
            raise HTTPException(
                status_code=404,
                detail="Customer or item not found"
            )

        base = result["BasePrice"]
        special = result["SpecialPrice"]
        invoice = result["InvoicePrice"]

        if special is not None and special > 0:
            price = special
            discount = result["SpecialDiscount"] or 0

        elif invoice is not None and invoice > 0:
            price = invoice
            discount = result["InvoiceDiscount"] or 0

        else:
            price = base
            discount = 0

        if price is None or price <= 0:
            raise HTTPException(
                status_code=404,
                detail="Price not available"
            )

        return {
            "base": float(base) if base is not None else None,
            "price": float(price),
            "discount": float(discount)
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