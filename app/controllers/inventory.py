import logging

from fastapi import APIRouter, HTTPException

from app.service.inventory.analytics import analyze_inventory
from app.utils.db import get_db_connection

router = APIRouter(
    prefix="/api",
    tags=["Inventory"],
)

logger = logging.getLogger(__name__)


@router.get("/inventory-health")
def get_inventory_health():
    connection = None

    try:
        connection = get_db_connection()

        result = analyze_inventory(connection)

        return {
            "summary": result["summary"],
            "stockout_watch": result["stockout_watch"],
        }

    except Exception as exc:
        logger.exception("Failed to analyze inventory")

        raise HTTPException(
            status_code=500,
            detail="Failed to analyze inventory",
        ) from exc

    finally:
        if connection is not None:
            connection.close()