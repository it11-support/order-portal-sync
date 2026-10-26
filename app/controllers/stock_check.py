from fastapi import APIRouter, Query, HTTPException
from app.utils.db import get_db_connection
import pymssql

router = APIRouter(prefix="/api", tags=["Stock Check"])


@router.get("/stock")
def check_stock(itemcode: str = Query(...)):
    conn = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(as_dict=True)

        cursor.execute("""
          SELECT
              I.ItemCode,
              COALESCE(
                  SUM(W.OnHand - W.IsCommited), 0
              ) AS Available,
              I.InvntryUom AS UoM
          FROM OITM I
          LEFT JOIN OITW W
              ON W.ItemCode = I.ItemCode
          WHERE I.ItemCode = %s
          GROUP BY I.ItemCode, I.InvntryUom
      """, (itemcode,))

        result = cursor.fetchone()

        if not result:
            raise HTTPException(
                status_code=404,
                detail="Item not found"
            )

        return result

    except HTTPException:
        raise
    except pymssql.Error:
        raise HTTPException(
            status_code=500,
            detail="Database query failed"
        )
    finally:
        if conn:
            conn.close()