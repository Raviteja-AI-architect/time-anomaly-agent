"""Main FastAPI application for the Time Anomaly Agent API.

Run locally: uvicorn src.api.app:app --reload --port 8000
"""

from fastapi import FastAPI

from src.api.auth import router as auth_router
from src.api.hitl import router as hitl_router
from src.sms.webhook import router as sms_router

app = FastAPI(
    title="Time Anomaly Agent API",
    version="0.1.0",
    description="HITL Dashboard and SMS webhook for the Time Anomaly Agent.",
)

app.include_router(auth_router)
app.include_router(hitl_router)
app.include_router(sms_router)
