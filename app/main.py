from fastapi import FastAPI, Depends
from app.controllers.price_check import router as price_router
from app.controllers.stock_check import router as stock_router
from app.controllers.inventory import router as inventory_router

from app.middleware.auth import verify_service_token

app = FastAPI()

app.include_router(
    price_router,
    dependencies=[Depends(verify_service_token)],
)

app.include_router(
    stock_router,
    dependencies=[Depends(verify_service_token)],
)

app.include_router(
    inventory_router,
    dependencies=[Depends(verify_service_token)],
)