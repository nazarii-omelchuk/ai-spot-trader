"""Portfolio summary and equity snapshots (PHASE 5 dashboard)."""
from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.models import EquitySnapshot
from app.portfolio.manager import get_portfolio_summary
from app.services.runtime import try_get_market_data
from app.services.settings import get_bot_settings

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/summary")
async def portfolio_summary(db: DBSession, _user: CurrentUser):
    """Live portfolio valuation: balances, PnL (realized/unrealized/today/7d/30d),
    ROI, drawdown vs the best equity snapshot, win rate."""
    settings = await get_bot_settings(db)
    mode = settings.mode

    md = try_get_market_data()
    prices: dict[str, float] = {}
    if md is not None:
        # Only open positions need quotes; collect distinct symbols first.
        from sqlalchemy import func

        from app.models import Position

        symbols = (
            await db.scalars(
                select(Position.symbol)
                .where(Position.status == "open", Position.mode == mode)
                .distinct()
            )
        ).all()
        for symbol in symbols:
            try:
                prices[symbol] = await md.last_price(symbol)
            except Exception:  # noqa: BLE001 — degrade to entry price
                continue

    # Live mode values the REAL Binance USDT free balance (PHASE 7); paper
    # keeps the simulated wallet. 0.0 on failure - honest degradation.
    usdt_balance: float | None = None
    if mode == "live":
        if md is not None:
            try:
                balances = await md.rest.account_balances()
                usdt_balance = next(
                    (b.free for b in balances if b.asset.upper() == "USDT"), 0.0
                )
            except Exception:  # noqa: BLE001
                usdt_balance = 0.0
        else:
            usdt_balance = 0.0

    summary = await get_portfolio_summary(
        db, settings, prices, mode=mode, usdt_balance=usdt_balance
    )
    return {
        "mode": summary.mode,
        "usdt_balance": summary.usdt_balance,
        "initial_balance": summary.initial_balance,
        "open_positions_value": summary.open_positions_value,
        "total_value": summary.total_value,
        "unrealized_pnl": summary.unrealized_pnl,
        "realized_pnl": summary.realized_pnl,
        "realized_pnl_today": summary.realized_pnl_today,
        "pnl_7d": summary.pnl_7d,
        "pnl_30d": summary.pnl_30d,
        "roi_pct": summary.roi_pct,
        "drawdown_pct": summary.drawdown_pct,
        "open_positions": summary.open_positions,
        "total_trades": summary.total_trades,
        "win_rate_pct": summary.win_rate_pct,
        "max_drawdown_pct": summary.max_drawdown_pct,
    }


@router.get("/equity")
async def equity_curve(
    db: DBSession,
    _user: CurrentUser,
    limit: int = Query(500, ge=10, le=2000),
):
    """Equity snapshots for the balance chart (oldest → newest, capped)."""
    rows = (
        await db.scalars(
            select(EquitySnapshot).order_by(EquitySnapshot.id.desc()).limit(limit)
        )
    ).all()
    rows.reverse()
    return {
        "count": len(rows),
        "items": [
            {
                "t": r.created_at.isoformat(timespec="seconds"),
                "total": r.total_value,
                "usdt": r.usdt_balance,
                "unrealized": r.unrealized_pnl,
                "realized": r.realized_pnl,
                "mode": r.mode,
            }
            for r in rows
        ],
    }
