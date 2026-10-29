import os
import secrets

from fastapi import Header, HTTPException

SERVICE_TOKEN = os.environ["SERVICE_TOKEN"]

def verify_service_token(
    x_service_token: str | None = Header(default=None),
):
    if not x_service_token or not secrets.compare_digest(
        x_service_token,
        SERVICE_TOKEN,
    ):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized service",
        )