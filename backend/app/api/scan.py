"""Scanner view: the latest evaluated signal per symbol from the journal."""
from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.market.universe import is_stable_quote
from app.models import SignalRecord
from app.services.runtime import try_get_market_data

router = APIRouter(prefix="/api/scan", tags=["scanner"])

RECENT_WINDOW = 600  # journal rows scanned to build the latest-per-symbol map


@router.get("/latest")
async def latest_scan(
    db: DBSession,
    _user: CurrentUser,
    limit: int = Query(50, ge=1, le=200),
    min_score: float = Query(0.0, ge=0.0, le=100.0),
):
    """Most recent signal for each symbol, newest activity first, with live price."""
    rows = (
        await db.scalars(
            select(SignalRecord).order_by(SignalRecord.id.desc()).limit(RECENT_WINDOW)
        )
    ).all()

    latest: dict[str, SignalRecord] = {}
    for row in rows:
        if row.symbol not in latest:
            latest[row.symbol] = row

    md = try_get_market_data()
    items: list[dict] = []
    for symbol, sig in latest.items():
        # Stablecoin pairs are never traded; stale journal rows (scored before
        # the universe filter existed) must not surface in the scanner either.
        if is_stable_quote(symbol):
            continue
        if sig.score < min_score:
            continue
        price: float | None = None
        if md is not None:
            try:
                price = await md.last_price(symbol)
            except Exception:  # noqa: BLE001 — offline is fine, price stays None
                price = None
        indicators = sig.indicators or {}
        items.append(
            {
                "symbol": symbol,
                "direction": sig.direction,
                "score": sig.score,
                "status": sig.status,
                "reason": sig.reason,
                "timeframe": sig.timeframe,
                "price": price,
                "signal_at": sig.created_at.isoformat(timespec="seconds"),
                "mode": sig.mode,
                "strategy": indicators.get("strategy"),
                "phase": indicators.get("phase"),
                "strength": indicators.get("strength"),
                "candle_time": indicators.get("candle_time"),
                "dip_atr": indicators.get("dip_atr"),
                "entry_price": indicators.get("entry_price"),
                "stop_loss": indicators.get("stop_loss"),
                "take_profit": indicators.get("take_profit"),
                "net_rr": indicators.get("net_rr"),
            }
        )
        if len(items) >= limit:
            break

    items.sort(key=lambda x: x["score"], reverse=True)
    return {"count": len(items), "items": items}
