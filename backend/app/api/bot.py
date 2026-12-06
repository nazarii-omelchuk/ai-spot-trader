"""Bot control endpoints: start / stop / emergency / status."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.bot.runner import try_get_runner
from app.config import settings
from app.models import ErrorLog, OrderIntent, Position, SignalRecord, Trade
from app.trading.accounting import execution_lock
from app.schemas import BotStateResponse, ModeSwitchRequest, ModeSwitchResponse
from app.services.settings import get_bot_settings, get_bot_state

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
    async with execution_lock("bot-control"):
        return await _start_bot(db)


async def _start_bot(db):
    state = await get_bot_state(db)
    if state.mode == "live" and not settings.live_trading_enabled:
        raise HTTPException(
            status_code=400,
            detail="Live trading is disabled (LIVE_TRADING_ENABLED=false). Paper mode only.",
        )
    if state.mode == "live" and not settings.binance_configured:
        raise HTTPException(
            status_code=400,
            detail="Live mode requires Binance API keys (read + spot trade permissions).",
        )
    ok, message = await _runner_or_404().start()
    if not ok:
        raise HTTPException(status_code=409, detail=message)
    return {"status": "ok", "message": message}


@router.post("/mode", response_model=ModeSwitchResponse)
async def switch_mode(body: ModeSwitchRequest, db: DBSession, _user: CurrentUser):
    async with execution_lock("bot-control"):
        runner = try_get_runner()
        lock = runner.trading_manager.execution_lock if runner is not None else execution_lock("mode-switch")
        async with lock:
            return await _switch_mode(body, db)


async def _switch_mode(body, db):
    """Switch trading mode. Switching TO live requires the PHASE 7 double
    confirmation: two separate calls, both carrying the exact confirm phrase,
    the second within 60 seconds of the first. Additional hard gates:
    LIVE_TRADING_ENABLED=true in the environment, Binance API keys present,
    the bot loop must be stopped and no open positions may exist."""
    from app.services import confirm as confirm_svc
    from app.services.settings import save_bot_settings

    current = await get_bot_settings(db)
    state = await get_bot_state(db)

    if body.mode == current.mode:
        await confirm_svc.clear(db)
        return ModeSwitchResponse(
            mode=current.mode, status="unchanged",
            message=f"Already in {current.mode} mode",
        )

    runner = try_get_runner()
    if (runner is not None and runner.is_running) or state.status in {"starting", "running", "stopping"}:
        raise HTTPException(status_code=409, detail="Stop the bot before switching trading mode.")
    open_count = len((await db.scalars(select(Position).where(Position.status == "open"))).all())
    if open_count:
        raise HTTPException(status_code=409, detail=f"Close all open positions first ({open_count} open, including residual dust).")
    if await db.scalar(select(OrderIntent.id).where(OrderIntent.active_key.is_not(None)).limit(1)):
        raise HTTPException(status_code=409, detail="Reconcile unresolved exchange orders before changing trading mode.")

    if body.mode == "paper":
        await save_bot_settings(db, current.model_copy(update={"mode": "paper"}))
        state.mode = "paper"
        await db.commit()
        await confirm_svc.clear(db)
        return ModeSwitchResponse(
            mode="paper", status="switched",
            message="Switched to PAPER mode",
        )

    # --- target mode: LIVE (every gate below is intentional) ---
    if not settings.live_trading_enabled:
        raise HTTPException(
            status_code=400,
            detail=(
                "Live trading is disabled in the environment "
                "(LIVE_TRADING_ENABLED=false). Enable it explicitly in backend/.env."
            ),
        )
    if not settings.binance_configured:
        raise HTTPException(
            status_code=400,
            detail="Live mode requires Binance API keys with spot trading permission.",
        )
    if body.confirm.strip() != confirm_svc.CONFIRM_PHRASE:
        raise HTTPException(
            status_code=400,
            detail=f'Confirmation required: repeat the exact phrase "{confirm_svc.CONFIRM_PHRASE}".',
        )

    executed = await confirm_svc.consume_or_arm(db)
    if not executed:
        return ModeSwitchResponse(
            mode="paper", status="armed",
            message=(
                "First confirmation received. Repeat the request with the same "
                "phrase within 60 seconds to activate LIVE trading."
            ),
            confirmation_required=True,
            confirm_phrase=confirm_svc.CONFIRM_PHRASE,
        )

    await save_bot_settings(db, current.model_copy(update={"mode": "live"}))
    state.mode = "live"
    await db.commit()
    db.add(
        ErrorLog(
            level="WARNING",
            source="mode_switch",
            message="LIVE trading ACTIVATED: real funds on Binance Spot",
        )
    )
    await db.commit()
    return ModeSwitchResponse(
        mode="live", status="switched",
        message="LIVE mode activated. Start the bot to trade with real funds.",
    )


@router.post("/stop")
async def stop_bot(_db: DBSession, _user: CurrentUser):
    async with execution_lock("bot-control"):
        ok, message = await _runner_or_404().stop()
    if not ok:
        raise HTTPException(status_code=409, detail=message)
    return {"status": "ok", "message": message}


@router.post("/emergency")
async def emergency_stop(_db: DBSession, _user: CurrentUser):
    async with execution_lock("bot-control"):
        ok, message = await _runner_or_404().emergency_stop()
    return {"status": "ok" if ok else "error", "message": message}


@router.post("/emergency-clear")
async def emergency_clear(_db: DBSession, _user: CurrentUser):
    async with execution_lock("bot-control"):
        ok, message = await _runner_or_404().clear_emergency()
    if not ok:
        raise HTTPException(status_code=409, detail=message)
    return {"status": "ok", "message": message}
