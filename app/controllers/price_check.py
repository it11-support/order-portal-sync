from fastapi import APIRouter, Query, HTTPException
from app.utils.db import get_db_connection

router = APIRouter(prefix="/api", tags=["Price Check"])


@router.get("/price")
def check_price(
    cardcode: str = Query(...),
    itemcode: str = Query(...)
):
    try:
        conn = get_db_connection()
        try:
            cursor = conn.cursor(as_dict=True)

            cursor.execute("""
                SELECT
                    C.CardCode,
                    I.ItemCode,
                    PL.Price AS BasePrice,
                    CASE
                        WHEN SP.Price IS NOT NULL AND SP.Price > 0
                        THEN SP.Price
                        ELSE PL.Price
                    END AS ActualPrice,
                    ISNULL(SP.Discount, 0) AS Discount
                FROM OCRD C
                INNER JOIN OITM I ON I.ItemCode = %s
                LEFT JOIN ITM1 PL
                    ON PL.ItemCode = I.ItemCode
                    AND PL.PriceList = C.ListNum
                LEFT JOIN OSPP SP
                    ON SP.CardCode = C.CardCode
                    AND SP.ItemCode = I.ItemCode
                WHERE C.CardCode = %s
            """, (itemcode, cardcode))

            result = cursor.fetchone()

            if not result:
                raise HTTPException(
                    status_code=404,
                    detail="Customer or item not found"
                )

            return result
        finally:
            conn.close()

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Database query failed"
        )