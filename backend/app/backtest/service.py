"""Backtest service: history fetching (paginated) + result persistence."""
from __future__ import annotations

import logging
import time

import pandas as pd

from app.backtest.engine import BacktestReport, run_backtest
from app.exchange.client import BinanceRestClient
from app.market.data import MarketDataService
from app.models import BacktestResult, utcnow
from app.schemas import BotSettings

logger = logging.getLogger(__name__)

KLINE_LIMIT_PER_CALL = 1000  # Binance max
MAX_TOTAL_BARS = 30_000  # ~104 days of 5m
BAR_MS = 5 * 60 * 1000


async def fetch_5m_history(
    client: BinanceRestClient, symbol: str, days: int, extra_warmup_bars: int = 2500
) -> pd.DataFrame:
    """Fetch `days` of 5m klines (+ warmup buffer) as an OHLCV DataFrame."""
    total = min(days * 288 + extra_warmup_bars, MAX_TOTAL_BARS)
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - total * BAR_MS

    frames: list = []
    cursor = start_ms
    while cursor < end_ms and len(frames) < total:
        batch = await client.klines(symbol, "5m", limit=KLINE_LIMIT_PER_CALL, start_time=cursor)
        if not batch:
            break
        frames.extend(batch)
        cursor = batch[-1].open_time + BAR_MS
        if len(batch) < KLINE_LIMIT_PER_CALL:
            break

    from app.exchange.client import klines_to_dataframe

    return klines_to_dataframe(frames)


async def run_and_save(
    db,
    md: MarketDataService,
    *,
    symbol: str,
    days: int,
    settings: BotSettings,
    initial_balance: float = 100.0,
    every_n_bars: int = 1,
    name: str = "",
) -> tuple[BacktestResult, BacktestReport]:
    """Fetch history, run the backtest, persist and return the result row."""
    df5 = await fetch_5m_history(md.rest, symbol, days)
    report = run_backtest(
        symbol, df5, settings, initial_balance=initial_balance, every_n_bars=every_n_bars
    )

    row = BacktestResult(
        name=name or f"{symbol} {days}d",
        symbol=symbol,
        timeframe="5m",
        strategy=settings.strategy.name,
        start=report.period_start,
        end=report.period_end,
        params={**report.params, "initial_balance": initial_balance, "days": days},
        metrics=_metrics_for_db(report),
    )
    db.add(row)
    await db.commit()
    logger.info("Backtest %s saved: roi=%s trades=%s", symbol, report.total_return_pct, report.total_trades)
    return row, report


def _metrics_for_db(report: BacktestReport) -> dict:
    """Headline metrics + the full trades/equity payload (bounded by the
    engine: equity curve <= ~500 points). The list endpoint strips the
    heavy keys; the detail endpoint returns them."""
    return {
        "total_return_pct": report.total_return_pct,
        "buy_hold_return_pct": report.buy_hold_return_pct,
        "final_equity": report.final_equity,
        "total_trades": report.total_trades,
        "wins": report.wins,
        "losses": report.losses,
        "win_rate_pct": report.win_rate_pct,
        "profit_factor": report.profit_factor,
        "avg_rr": report.avg_rr,
        "max_drawdown_pct": report.max_drawdown_pct,
        "sharpe": report.sharpe,
        "signals_generated": report.signals_generated,
        "bars_analyzed": report.bars_analyzed,
        "period_start": report.period_start,
        "period_end": report.period_end,
        "trades": report.trades,
        "equity_curve": report.equity_curve,
    }
