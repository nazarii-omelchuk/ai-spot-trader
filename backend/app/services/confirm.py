"""Double-confirmation state machine for switching into LIVE trading (PHASE 7).

The flow requires TWO separate API calls that BOTH carry the exact phrase
``I UNDERSTAND``:

  call 1 (phrase OK)  -> arms a pending confirmation (60s TTL), HTTP 400
                         with ``confirmation_required=True``;
  call 2 (phrase OK, <= 60s later) -> confirmation consumed, switch executes.

The pending state lives in the DB (Setting row) so it survives restarts and is
wiped by the per-test table truncation.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Setting, utcnow

CONFIRM_KEY = "live_mode_confirm"
CONFIRM_PHRASE = "I UNDERSTAND"
CONFIRM_TTL_SEC = 60.0


async def read_pending(db: AsyncSession) -> dt.datetime | None:
    row = await db.scalar(select(Setting).where(Setting.key == CONFIRM_KEY))
    if row is None or not isinstance(row.value, dict):
        return None
    raw = row.value.get("armed_at")
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(str(raw))
    except ValueError:
        return None


async def arm(db: AsyncSession) -> None:
    row = await db.scalar(select(Setting).where(Setting.key == CONFIRM_KEY))
    if row is None:
        row = Setting(key=CONFIRM_KEY)
        db.add(row)
    row.value = {"armed_at": utcnow().isoformat(timespec="seconds")}
    row.updated_at = utcnow()
    await db.commit()


async def clear(db: AsyncSession) -> None:
    row = await db.scalar(select(Setting).where(Setting.key == CONFIRM_KEY))
    if row is not None:
        await db.delete(row)
        await db.commit()


async def consume_or_arm(db: AsyncSession) -> bool:
    """True when a fresh pending confirmation was consumed; otherwise arms one."""
    armed_at = await read_pending(db)
    if armed_at is None:
        await arm(db)
        return False
    if (utcnow() - armed_at).total_seconds() > CONFIRM_TTL_SEC:
        # Stale confirmation: re-arm and require the phrase again.
        await arm(db)
        return False
    await clear(db)
    return True
