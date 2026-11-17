"""Bot configuration API (risk, strategy, scanner, fees)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser, DBSession
from app.config import settings as app_settings
from app.schemas import BotSettings, BotSettingsResponse
from app.services.settings import get_bot_settings, save_bot_settings

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=BotSettingsResponse)
async def read_settings(db: DBSession, _user: CurrentUser) -> BotSettingsResponse:
    current = await get_bot_settings(db)
    return BotSettingsResponse(**current.model_dump())


@router.put("", response_model=BotSettingsResponse)
async def update_settings(body: BotSettings, db: DBSession, _user: CurrentUser) -> BotSettingsResponse:
    current = await get_bot_settings(db)
    if body.mode == "live" and current.mode != "live":
        raise HTTPException(
            status_code=400,
            detail=(
                "Switching to live mode requires the Phase 7 confirmation flow: "
                "POST /api/bot/mode with the double confirmation."
            ),
        )
    row = await save_bot_settings(db, body)
    current = await get_bot_settings(db)
    return BotSettingsResponse(
        **current.model_dump(),
        updated_at=row.updated_at.isoformat(timespec="seconds") if row.updated_at else None,
    )
