"""System status endpoint used by the dashboard."""
from __future__ import annotations

import datetime as dt
import time

from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import CurrentUser, DBSession
from app.config import settings
from app.models import BotState
from app.schemas import BotStateResponse, SystemStatusResponse
from app.services import runtime
from app.services.settings import get_bot_state

router = APIRouter(prefix="/api/system", tags=["system"])


def _iso(value: dt.datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


@router.get("/status", response_model=SystemStatusResponse)
async def system_status(db: DBSession, _user: CurrentUser) -> SystemStatusResponse:
    try:
        await db.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception:
        db_status = "error"

    state: BotState = await get_bot_state(db)
    uptime = max(0.0, time.time() - settings.started_at_ts) if settings.started_at_ts else 0.0
    return SystemStatusResponse(
        app_version=settings.app_version,
        uptime_seconds=round(uptime, 1),
        database=db_status,
        bot=BotStateResponse(
            status=state.status,
            mode=state.mode,
            emergency_stop=state.emergency_stop,
            started_at=_iso(state.started_at),
            last_sync_at=_iso(state.last_sync_at),
            last_error=state.last_error,
            last_error_at=_iso(state.last_error_at),
        ),
        binance_configured=settings.binance_configured,
        binance_online=runtime.is_binance_online(),
        paper_mode=settings.paper_mode,
        live_trading_enabled=settings.live_trading_enabled,
    )
