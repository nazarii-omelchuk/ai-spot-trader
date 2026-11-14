"""Health endpoint (public — used by the UI and monitoring)."""
from __future__ import annotations

from fastapi import APIRouter

from app.config import settings
from app.models import utcnow
from app.schemas import HealthResponse

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        time=utcnow().isoformat(timespec="seconds"),
    )
