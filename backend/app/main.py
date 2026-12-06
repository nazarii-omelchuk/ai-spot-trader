"""AI Spot Trader — FastAPI application entry point."""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    account,
    auth,
    backtest as backtest_api,
    bot as bot_api,
    health,
    market,
    portfolio as portfolio_api,
    errors as errors_api,
    scan as scan_api,
    settings as settings_api,
    signals as signals_api,
    system,
    trading as trading_api,
)
from app.config import settings
from app.core.logging import setup_logging
from app.database import SessionLocal, dispose_db, init_db
from app.market.data import MarketDataService
from app.services import runtime
from app.services.settings import ensure_defaults

logger = logging.getLogger(__name__)


async def _init_market_data() -> None:
    """Create the market data service and (best effort) start the WS price feed."""
    md = MarketDataService.create()
    runtime.set_market_data(md)
    try:
        await md.rest.ping()
        runtime.set_binance_online(True)
        logger.info("Binance API reachable")
    except Exception as exc:  # noqa: BLE001 — startup must not fail offline
        runtime.set_binance_online(False)
        logger.warning("Binance API unreachable at startup: %s", exc)
        return
    try:
        top = await md.rest.ticker_24h()
        from app.market.universe import is_stable_quote

        usdt = [t.symbol for t in top if t.symbol.endswith("USDT") and not is_stable_quote(t.symbol)]
        usdt.sort(key=lambda s: next(t.quote_volume for t in top if t.symbol == s), reverse=True)
        watch = usdt[:10]
        await md.ensure_symbol_infos(watch)
        await md.start_stream(watch)
        logger.info("WS kline stream started for %s", watch)
    except Exception as exc:  # noqa: BLE001
        logger.warning("WS stream not started: %s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    settings.started_at_ts = time.time()
    logger.info("Starting %s v%s (paper_mode=%s, live_trading_enabled=%s)",
                settings.app_name, settings.app_version, settings.paper_mode, settings.live_trading_enabled)
    await init_db()
    async with SessionLocal() as session:
        await ensure_defaults(session)
    logger.info("Database initialized: %s", settings.database_url.split("@")[-1])
    await _init_market_data()
    await _init_bot_runner()
    yield
    logger.info("Shutting down")
    from app.bot.runner import set_runner as set_bot_runner
    from app.bot.runner import try_get_runner as try_get_bot_runner

    runner = try_get_bot_runner()
    if runner is not None:
        try:
            await runner.stop()
        except Exception as exc:  # noqa: BLE001 — shutdown must continue
            logger.warning("Bot runner stop on shutdown failed: %s", exc)
        set_bot_runner(None)
    md = runtime._market_data  # noqa: SLF001 — module singleton teardown
    if md is not None:
        await md.close()
    await dispose_db()


async def _init_bot_runner() -> None:
    """Create the BotRunner singleton so bot APIs can control it."""
    md = runtime._market_data
    if md is None:
        logger.warning("Bot runner not started: market data unavailable")
        return
    from app.bot.runner import BotRunner, set_runner

    # A persisted "running" state describes the previous process, not this
    # idle runner. Preserve the emergency latch and require an explicit start.
    from app.models import utcnow
    from app.services.settings import get_bot_settings, get_bot_state

    async with SessionLocal() as db:
        configured = await get_bot_settings(db)
        state = await get_bot_state(db)
        state.mode = configured.mode
        state.status = "emergency_stopped" if state.emergency_stop else "stopped"
        state.stopped_at = utcnow()
        await db.commit()
    set_runner(BotRunner(md))
    logger.info("Bot runner initialized")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5273",
            "http://127.0.0.1:5273",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router)  # public
    app.include_router(auth.router)
    app.include_router(system.router)
    app.include_router(settings_api.router)
    app.include_router(market.router)
    app.include_router(account.router)
    app.include_router(bot_api.router)
    app.include_router(trading_api.router)
    app.include_router(backtest_api.router)
    app.include_router(portfolio_api.router)
    app.include_router(signals_api.router)
    app.include_router(errors_api.router)
    app.include_router(scan_api.router)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return app


app = create_app()
