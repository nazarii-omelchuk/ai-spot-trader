"""Signal journal: every evaluated signal is persisted by the bot runner."""
from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.models import SignalRecord

router = APIRouter(prefix="/api/signals", tags=["signals"])


@router.get("")
async def list_signals(
    db: DBSession,
    _user: CurrentUser,
    limit: int = Query(100, ge=1, le=500),
    min_score: float = Query(0.0, ge=0.0, le=100.0),
    symbol: str = Query("", max_length=20),
):
    """Most recent signals, newest first (all of them, including sub-threshold)."""
    query = select(SignalRecord).order_by(SignalRecord.id.desc()).limit(limit)
    if min_score > 0:
        query = query.where(SignalRecord.score >= min_score)
    if symbol:
        query = query.where(SignalRecord.symbol == symbol.upper())
    rows = (await db.scalars(query)).all()
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "symbol": r.symbol,
                "direction": r.direction,
                "score": r.score,
                "timeframe": r.timeframe,
                "mode": r.mode,
                "status": r.status,
                "reason": r.reason,
                "created_at": r.created_at.isoformat(timespec="seconds"),
            }
            for r in rows
        ],
    }
