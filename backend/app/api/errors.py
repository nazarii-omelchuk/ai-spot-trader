"""Error log journal (PHASE 6)."""
from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.models import ErrorLog

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/errors")
async def list_errors(
    db: DBSession,
    _user: CurrentUser,
    limit: int = Query(50, ge=1, le=200),
    level: str = Query("", pattern="^(ERROR|WARNING|)$"),
):
    """Most recent daemon/application errors, newest first."""
    query = select(ErrorLog).order_by(ErrorLog.id.desc()).limit(limit)
    if level:
        query = query.where(ErrorLog.level == level)
    rows = (await db.scalars(query)).all()
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "level": r.level,
                "source": r.source,
                "message": r.message,
                "detail": r.detail,
                "created_at": r.created_at.isoformat(timespec="seconds"),
            }
            for r in rows
        ],
    }
