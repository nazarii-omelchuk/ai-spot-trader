"""Positions and trades endpoints (paper + live history)."""
from __future__ import annotations

import math

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.bot.runner import try_get_runner
from app.models import Position, Trade
from app.services.runtime import try_get_market_data
from app.services.settings import get_bot_settings
from app.trading.accounting import remaining_basis

router = APIRouter(prefix="/api", tags=["positions"])


def _position_dict(p: Position, price: float | None) -> dict:
    current = price if price is not None and math.isfinite(price) and price > 0 else None
    unrealized = (current * p.quantity - remaining_basis(p) if current is not None else None) if p.status == "open" else 0.0
    return {
        "id": p.id,
        "symbol": p.symbol,
        "mode": p.mode,
        "status": p.status,
        "quantity": p.quantity,
        "entry_price": p.entry_price,
        "quote_spent": p.quote_spent,
        "fees_paid": p.fees_paid,
        "remaining_cost_basis": remaining_basis(p),
        "realized_pnl": p.realized_pnl or 0.0,
        "protection_status": p.protection_status,
        "execution_error": p.execution_error,
        "strategy_state": p.strategy_state or {},
        "stop_loss": p.stop_loss,
        "take_profit": p.take_profit,
        "trailing_active": p.trailing_active,
        "reason_open": p.reason_open,
        "reason_close": p.reason_close,
        "pnl": p.pnl,
        "current_price": current,
        "price_available": current is not None,
        "unrealized_pnl": round(unrealized, 8) if unrealized is not None else None,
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
                    continue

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
        if not math.isfinite(price) or price <= 0:
            raise ValueError("Invalid current price")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"Price unavailable: {exc}") from exc

    from app.config import settings as app_config
    from app.exchange.client import ExecutionUnknown, BinanceAPIError
    from app.trading.live import LiveEngine, LiveOrderError
    from app.trading.paper import PaperEngine

    # Liquidation remains available when new live BUY orders are disabled.
    if position.mode == "live" and not app_config.binance_configured:
        raise HTTPException(status_code=503, detail="Binance credentials are required to close a live position.")
    runner = try_get_runner()
    try:
        if (runner is not None and position_id in runner.trading_manager.positions
                and runner.trading_manager.positions[position_id].mode == position.mode):
            closed = await runner.trading_manager.close_manual(db, position_id, price)
        else:
            configured = await get_bot_settings(db)
            if position.mode == "live":
                engine = LiveEngine(md.rest, fee_bps=configured.fees.taker_bps, slippage_bps=configured.fees.slippage_bps)
            elif position.mode == "paper":
                engine = PaperEngine(fee_bps=configured.fees.taker_bps, slippage_bps=configured.fees.slippage_bps)
            else:
                raise HTTPException(status_code=409, detail="Unknown position mode; no order sent.")
            closed = await engine.close_position(db, position, price, reason="manual close (ui)")
    except (ExecutionUnknown, LiveOrderError, BinanceAPIError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=f"Position close requires attention: {exc}") from exc
    if closed is None:
        closed = await db.get(Position, position_id, populate_existing=True)
    if closed is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return {"status": "ok" if closed.status == "closed" else "partial", "position": _position_dict(closed, price)}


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
                "fee_quote": t.fee_quote,
                "realized_pnl": t.realized_pnl,
                "client_order_id": t.client_order_id,
                "exchange_order_id": t.exchange_order_id,
                "mode": t.mode,
                "status": t.status,
                "reason": t.reason,
                "executed_at": t.executed_at.isoformat(timespec="seconds") if t.executed_at else None,
            }
            for t in rows
        ],
    }
