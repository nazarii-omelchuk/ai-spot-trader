"""AI Spot Trader — FastAPI application entry point."""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import auth, health, settings as settings_api, system
from app.config import settings
from app.core.logging import setup_logging
from app.database import SessionLocal, dispose_db, init_db
from app.services.settings import ensure_defaults

logger = logging.getLogger(__name__)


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
    yield
    logger.info("Shutting down")
    await dispose_db()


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

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return app


app = create_app()
