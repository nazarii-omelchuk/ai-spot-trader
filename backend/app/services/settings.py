"""Bot settings and bot state persistence."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BotState, Setting, utcnow
from app.schemas import BotSettings

BOT_SETTINGS_KEY = "bot_settings"
BOT_STATE_ID = 1


async def ensure_defaults(db: AsyncSession) -> None:
    """Create the settings row and the singleton bot state row if missing."""
    if await db.scalar(select(Setting).where(Setting.key == BOT_SETTINGS_KEY)) is None:
        db.add(Setting(key=BOT_SETTINGS_KEY, value=BotSettings().model_dump()))
    if await db.get(BotState, BOT_STATE_ID) is None:
        db.add(BotState(id=BOT_STATE_ID, status="stopped", mode="paper"))
    await db.commit()


async def get_bot_settings(db: AsyncSession) -> BotSettings:
    row = await db.scalar(select(Setting).where(Setting.key == BOT_SETTINGS_KEY))
    if row is None:
        return BotSettings()
    try:
        return BotSettings.model_validate(row.value)
    except Exception:
        return BotSettings()


async def save_bot_settings(db: AsyncSession, bot_settings: BotSettings) -> Setting:
    row = await db.scalar(select(Setting).where(Setting.key == BOT_SETTINGS_KEY))
    if row is None:
        row = Setting(key=BOT_SETTINGS_KEY)
        db.add(row)
    row.value = bot_settings.model_dump()
    row.updated_at = utcnow()
    await db.commit()
    return row


async def get_bot_state(db: AsyncSession) -> BotState:
    state = await db.get(BotState, BOT_STATE_ID)
    if state is None:
        state = BotState(id=BOT_STATE_ID, status="stopped", mode="paper")
    return state
