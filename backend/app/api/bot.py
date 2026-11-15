"""Bot control endpoints: start / stop / emergency / status."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.bot.runner import try_get_runner
from app.config import settings
from app.models import Position, SignalRecord, Trade
from app.schemas import BotStateResponse
from app.services.settings import get_bot_state

router = APIRouter(prefix="/api/bot", tags=["bot"])


def _runner_or_404():
    runner = try_get_runner()
    if runner is None:
        raise HTTPException(status_code=503, detail="Bot runner not initialized")
    return runner


@router.get("/status")
async def bot_status(db: DBSession, _user: CurrentUser):
    from sqlalchemy import func

    state = await get_bot_state(db)
    open_count = len(
        (await db.scalars(select(Position).where(Position.status == "open"))).all()
    )
    trades_count = await db.scalar(select(func.count()).select_from(Trade))
    signals_count = await db.scalar(select(func.count()).select_from(SignalRecord))
    runner = try_get_runner()
    loop_alive = runner.is_running if runner is not None else False
    return {
        "state": BotStateResponse(
            status=state.status,
            mode=state.mode,
            emergency_stop=state.emergency_stop,
            started_at=state.started_at.isoformat(timespec="seconds") if state.started_at else None,
            last_sync_at=state.last_sync_at.isoformat(timespec="seconds") if state.last_sync_at else None,
            last_error=state.last_error,
            last_error_at=state.last_error_at.isoformat(timespec="seconds") if state.last_error_at else None,
        ),
        "loop_alive": loop_alive,
        "open_positions": open_count,
        "total_trades": int(trades_count or 0),
        "total_signals": int(signals_count or 0),
        "watchlist_size": len(runner._watchlist) if runner is not None else 0,  # noqa: SLF001
        "live_trading_enabled": settings.live_trading_enabled,
    }


@router.post("/start")
async def start_bot(db: DBSession, _user: CurrentUser):
    state = await get_bot_state(db)
    if state.mode == "live" and not settings.live_trading_enabled:
        raise HTTPException(
            status_code=400,
            detail="Live trading is disabled (LIVE_TRADING_ENABLED=false). Paper mode only.",
        )
    ok, message = await _runner_or_404().start()
    if not ok:
        raise HTTPException(status_code=409, detail=message)
    return {"status": "ok", "message": message}


@router.post("/stop")
async def stop_bot(_db: DBSession, _user: CurrentUser):
    ok, message = await _runner_or_404().stop()
    if not ok:
        raise HTTPException(status_code=409, detail=message)
    return {"status": "ok", "message": message}


@router.post("/emergency")
async def emergency_stop(_db: DBSession, _user: CurrentUser):
    ok, message = await _runner_or_404().emergency_stop()
    return {"status": "ok" if ok else "error", "message": message}


@router.post("/emergency-clear")
async def emergency_clear(_db: DBSession, _user: CurrentUser):
    ok, message = await _runner_or_404().clear_emergency()
    if not ok:
        raise HTTPException(status_code=409, detail=message)
    return {"status": "ok", "message": message}
