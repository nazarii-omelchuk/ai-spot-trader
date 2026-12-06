"""Portfolio Manager: balances, PnL accounting, equity snapshots (paper mode)."""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EquitySnapshot, Position, Setting, Trade, utcnow
from app.schemas import BotSettings

PORTFOLIO_KEY = "portfolio_paper"
DEFAULT_INITIAL_BALANCE = 100.0  # USDT (master prompt)


@dataclass(slots=True)
class PaperPortfolioState:
    usdt: float = DEFAULT_INITIAL_BALANCE
    initial: float = DEFAULT_INITIAL_BALANCE


@dataclass(slots=True)
class PortfolioSummary:
    mode: str
    usdt_balance: float
    initial_balance: float
    open_positions_value: float
    total_value: float
    unrealized_pnl: float
    realized_pnl: float
    realized_pnl_today: float
    pnl_7d: float
    pnl_30d: float
    roi_pct: float
    drawdown_pct: float
    open_positions: int
    total_trades: int
    win_rate_pct: float | None
    max_drawdown_pct: float | None


async def load_paper_state(db: AsyncSession) -> PaperPortfolioState:
    row = await db.scalar(select(Setting).where(Setting.key == PORTFOLIO_KEY).execution_options(populate_existing=True))
    if row is None:
        state = PaperPortfolioState()
        await save_paper_state(db, state)
        return state
    try:
        return PaperPortfolioState(**row.value)
    except Exception:
        return PaperPortfolioState()


async def save_paper_state(db: AsyncSession, state: PaperPortfolioState, *, commit: bool = True) -> None:
    row = await db.scalar(select(Setting).where(Setting.key == PORTFOLIO_KEY))
    if row is None:
        row = Setting(key=PORTFOLIO_KEY)
        db.add(row)
    row.value = asdict(state)
    row.updated_at = utcnow()
    if commit:
        await db.commit()
    else:
        await db.flush()


async def get_portfolio_summary(
    db: AsyncSession,
    bot_settings: BotSettings,
    prices: dict[str, float],
    mode: str = "paper",
    usdt_balance: float | None = None,
    initial_balance: float | None = None,
) -> PortfolioSummary:
    """Portfolio valuation for one mode.

    Paper: balances come from the simulated ``portfolio_paper`` state.
    Live (PHASE 7): the caller passes the REAL Binance USDT free balance; the
    baseline for ROI is the first equity snapshot recorded in live mode (the
    balance seen when live started), falling back to the current balance.
    """
    state = await load_paper_state(db)
    live = mode == "live" and usdt_balance is not None
    if live:
        current_usdt = usdt_balance
        if initial_balance is not None:
            initial = initial_balance
        else:
            first_snapshot = await db.scalar(
                select(EquitySnapshot.total_value)
                .where(EquitySnapshot.mode == mode)
                .order_by(EquitySnapshot.id.asc())
                .limit(1)
            )
            initial = first_snapshot if first_snapshot is not None else current_usdt
    else:
        current_usdt = state.usdt
        initial = state.initial

    open_positions = (
        await db.scalars(select(Position).where(Position.status == "open", Position.mode == mode))
    ).all()
    closed_positions = (
        await db.scalars(select(Position).where(Position.status == "closed", Position.mode == mode))
    ).all()

    unrealized = 0.0
    positions_value = 0.0
    for position in open_positions:
        price = prices.get(position.symbol, position.entry_price)
        positions_value += position.quantity * price
        basis = position.remaining_cost_basis if position.remaining_cost_basis is not None else position.quote_spent
        unrealized += price * position.quantity - basis

    exits = (await db.scalars(select(Trade).where(Trade.mode == mode, Trade.side == "SELL", Trade.realized_pnl.is_not(None)))).all()
    accounted = {trade.position_id for trade in exits}
    legacy = [p for p in closed_positions if p.id not in accounted]
    realized = sum(t.realized_pnl or 0 for t in exits) + sum(p.pnl or 0 for p in legacy)

    now = utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    def realized_since(since: dt.datetime) -> float:
        result = 0.0
        for trade in exits:
            if trade.realized_events:
                for event in trade.realized_events:
                    when = dt.datetime.fromisoformat(event["at"].replace("Z", "+00:00"))
                    if when.tzinfo is not None:
                        when = when.astimezone(dt.timezone.utc).replace(tzinfo=None)
                    if since <= when <= now:
                        result += event["pnl"]
            elif trade.executed_at and since <= trade.executed_at <= now:
                result += trade.realized_pnl or 0
        return result
    realized_today = sum(
        p.pnl or 0.0 for p in legacy if p.closed_at and p.closed_at >= day_start
    ) + realized_since(day_start)
    week_ago = now - dt.timedelta(days=7)
    month_ago = now - dt.timedelta(days=30)
    pnl_7d = sum(p.pnl or 0.0 for p in legacy if p.closed_at and p.closed_at >= week_ago) + realized_since(week_ago)
    pnl_30d = sum(p.pnl or 0.0 for p in legacy if p.closed_at and p.closed_at >= month_ago) + realized_since(month_ago)

    total_value = current_usdt + positions_value
    roi = (total_value - initial) / initial * 100.0 if initial > 0 else 0.0

    # Drawdown vs the best equity snapshot so far.
    peak = await db.scalar(select(func.max(EquitySnapshot.total_value)).where(EquitySnapshot.mode == mode))
    peak = peak if peak is not None else max(total_value, initial)
    drawdown_pct = max(0.0, (peak - total_value) / peak * 100.0) if peak > 0 else 0.0
    snapshots = (await db.scalars(select(EquitySnapshot.total_value).where(EquitySnapshot.mode == mode).order_by(EquitySnapshot.id))).all()
    historical_peak = initial
    max_drawdown = 0.0
    for value in [*snapshots, total_value]:
        historical_peak = max(historical_peak, value)
        if historical_peak > 0:
            max_drawdown = max(max_drawdown, (historical_peak-value)/historical_peak*100)

    wins = sum(1 for p in closed_positions if (p.pnl or 0.0) > 0)
    win_rate = wins / len(closed_positions) * 100.0 if closed_positions else None

    return PortfolioSummary(
        mode=mode,
        usdt_balance=round(current_usdt, 8),
        initial_balance=initial,
        open_positions_value=round(positions_value, 8),
        total_value=round(total_value, 8),
        unrealized_pnl=round(unrealized, 8),
        realized_pnl=round(realized, 8),
        realized_pnl_today=round(realized_today, 8),
        pnl_7d=round(pnl_7d, 8),
        pnl_30d=round(pnl_30d, 8),
        roi_pct=round(roi, 3),
        drawdown_pct=round(drawdown_pct, 3),
        open_positions=len(open_positions),
        total_trades=len(closed_positions),
        win_rate_pct=round(win_rate, 1) if win_rate is not None else None,
        max_drawdown_pct=round(max_drawdown, 3),
    )


async def write_equity_snapshot(db: AsyncSession, summary: PortfolioSummary) -> None:
    db.add(
        EquitySnapshot(
            mode=summary.mode,
            total_value=summary.total_value,
            usdt_balance=summary.usdt_balance,
            unrealized_pnl=summary.unrealized_pnl,
            realized_pnl=summary.realized_pnl,
        )
    )
    await db.commit()
