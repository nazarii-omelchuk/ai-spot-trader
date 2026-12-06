"""Bot configuration API (risk, strategy, scanner, fees)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser, DBSession
from app.schemas import BotSettings, BotSettingsResponse
from app.services.settings import get_bot_settings, save_bot_settings
from app.trading.accounting import execution_lock

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=BotSettingsResponse)
async def read_settings(db: DBSession, _user: CurrentUser) -> BotSettingsResponse:
    current = await get_bot_settings(db)
    return BotSettingsResponse(**current.model_dump())


@router.put("", response_model=BotSettingsResponse)
async def update_settings(body: BotSettings, db: DBSession, _user: CurrentUser) -> BotSettingsResponse:
    async with execution_lock("bot-control"):
        return await _update_settings(body, db)


async def _update_settings(body: BotSettings, db) -> BotSettingsResponse:
    current = await get_bot_settings(db)
    if body.strategy.name not in {"trend_momentum", "trend_pullback_v1"}:
        raise HTTPException(status_code=422, detail="Unknown trading strategy")
    if body.mode != current.mode:
        raise HTTPException(
            status_code=400,
            detail=(
                "Change trading mode through POST /api/bot/mode. "
                "Settings cannot bypass the stopped-bot/open-position checks "
                "or the Live confirmation flow."
            ),
        )
    row = await save_bot_settings(db, body)
    current = await get_bot_settings(db)
    return BotSettingsResponse(
        **current.model_dump(),
        updated_at=row.updated_at.isoformat(timespec="seconds") if row.updated_at else None,
    )
