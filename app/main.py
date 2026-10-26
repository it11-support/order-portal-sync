from fastapi import FastAPI
from app.controllers.price_check import router as price_router
from app.controllers.stock_check import router as stock_router

app = FastAPI()

app.include_router(price_router)
app.include_router(stock_router)