"""Positions and trades endpoints (paper + live history)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.bot.runner import try_get_runner
from app.models import Position, Trade
from app.services.runtime import try_get_market_data

router = APIRouter(prefix="/api", tags=["positions"])


def _position_dict(p: Position, price: float | None) -> dict:
    current = price if price is not None else p.entry_price
    unrealized = (current - p.entry_price) * p.quantity
    return {
        "id": p.id,
        "symbol": p.symbol,
        "mode": p.mode,
        "status": p.status,
        "quantity": p.quantity,
        "entry_price": p.entry_price,
        "quote_spent": p.quote_spent,
        "fees_paid": p.fees_paid,
        "stop_loss": p.stop_loss,
        "take_profit": p.take_profit,
        "trailing_active": p.trailing_active,
        "reason_open": p.reason_open,
        "reason_close": p.reason_close,
        "pnl": p.pnl,
        "current_price": current,
        "unrealized_pnl": round(unrealized, 8),
        "opened_at": p.opened_at.isoformat(timespec="seconds") if p.opened_at else None,
        "closed_at": p.closed_at.isoformat(timespec="seconds") if p.closed_at else None,
    }


@router.get("/positions")
async def list_positions(
    db: DBSession,
    _user: CurrentUser,
    status: str = Query("open", pattern="^(open|closed|all)$"),
    limit: int = Query(100, ge=1, le=500),
):
    query = select(Position).order_by(Position.id.desc()).limit(limit)
    if status != "all":
        query = query.where(Position.status == status)
    rows = (await db.scalars(query)).all()

    md = try_get_market_data()
    prices: dict[str, float] = {}
    if md is not None:
        for row in rows:
            if row.symbol not in prices:
                try:
                    prices[row.symbol] = await md.last_price(row.symbol)
                except Exception:  # noqa: BLE001
                    prices[row.symbol] = row.entry_price

    return {
        "count": len(rows),
        "items": [_position_dict(row, prices.get(row.symbol)) for row in rows],
    }


@router.post("/positions/{position_id}/close")
async def close_position(position_id: int, db: DBSession, _user: CurrentUser):
    position = await db.get(Position, position_id)
    if position is None or position.status != "open":
        raise HTTPException(status_code=404, detail="Open position not found")

    md = try_get_market_data()
    if md is None:
        raise HTTPException(status_code=503, detail="Market data offline — cannot close safely")
    try:
        price = await md.last_price(position.symbol)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"Price unavailable: {exc}") from exc

    runner = try_get_runner()
    if runner is not None and position_id in runner.trading_manager.positions:
        closed = await runner.trading_manager.close_manual(db, position_id, price)
    else:
        from app.trading.paper import PaperEngine

        engine = PaperEngine()
        closed = await engine.close_position(db, position, price, reason="manual close (ui)")

    return {"status": "ok", "position": _position_dict(closed, closed.entry_price)}


@router.get("/trades")
async def list_trades(
    db: DBSession,
    _user: CurrentUser,
    limit: int = Query(100, ge=1, le=500),
):
    rows = (await db.scalars(select(Trade).order_by(Trade.id.desc()).limit(limit))).all()
    return {
        "count": len(rows),
        "items": [
            {
                "id": t.id,
                "position_id": t.position_id,
                "symbol": t.symbol,
                "side": t.side,
                "order_type": t.order_type,
                "quantity": t.quantity,
                "price": t.price,
                "quote_quantity": t.quote_quantity,
                "fee": t.fee,
                "fee_asset": t.fee_asset,
                "mode": t.mode,
                "status": t.status,
                "reason": t.reason,
                "executed_at": t.executed_at.isoformat(timespec="seconds") if t.executed_at else None,
            }
            for t in rows
        ],
    }
