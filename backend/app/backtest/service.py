"""Backtest service: history fetching (paginated) + result persistence."""
from __future__ import annotations

import logging
import time

import pandas as pd

from app.backtest.engine import BacktestReport, DEFAULT_WINDOWS, configured_intervals, execution_interval, run_backtest
from app.exchange.client import BinanceRestClient
from app.market.data import MarketDataService, _interval_seconds, validate_candles
from app.models import BacktestResult, utcnow
from app.schemas import BotSettings

logger = logging.getLogger(__name__)

KLINE_LIMIT_PER_CALL = 1000  # Binance max
MAX_TOTAL_BARS = 600_000  # includes full HTF warmup, including 250 daily bars on a 1m base
BAR_MS = 5 * 60 * 1000


async def fetch_5m_history(
    client: BinanceRestClient, symbol: str, days: int, extra_warmup_bars: int = 2500
) -> pd.DataFrame:
    """Compatibility entry point; evaluation bounds are carried as frame attrs."""
    return await fetch_history(client, symbol, days, base_interval="5m", warmup_bars=extra_warmup_bars)


async def fetch_history(client, symbol, days, *, base_interval, warmup_bars, end_ms=None) -> pd.DataFrame:
    """Fetch one frozen, closed UTC interval with deterministic pagination."""
    if not 1 <= days <= 90:
        raise ValueError("Backtest days must be in 1..90")
    bar_ms = _interval_seconds(base_interval) * 1000
    end_ms = int(time.time() * 1000) if end_ms is None else int(end_ms)
    end_ms = end_ms // bar_ms * bar_ms
    evaluation_start_ms = end_ms - days * 86400 * 1000
    total = days * 86400 // _interval_seconds(base_interval) + warmup_bars
    if total > MAX_TOTAL_BARS:
        raise ValueError("Requested history and warmup exceed the replay limit")
    start_ms = evaluation_start_ms - warmup_bars * bar_ms

    frames: list = []
    cursor = start_ms
    while cursor < end_ms and len(frames) < total:
        limit = min(KLINE_LIMIT_PER_CALL, total - len(frames))
        batch = await client.klines(symbol, base_interval, limit=limit, start_time=cursor, end_time=end_ms - 1)
        if not batch:
            break
        if batch[0].open_time < cursor or batch[-1].open_time >= end_ms:
            raise ValueError("Historical response falls outside requested bounds")
        frames.extend(batch)
        next_cursor = batch[-1].open_time + bar_ms
        if next_cursor <= cursor:
            raise ValueError("Historical pagination made no progress")
        cursor = next_cursor
        if len(batch) < limit:
            break

    from app.exchange.client import klines_to_dataframe

    end = pd.to_datetime(end_ms, unit="ms", utc=True)
    frame = validate_candles(klines_to_dataframe(frames), base_interval, as_of=end)
    if len(frame) != total or frame.index[0] != pd.to_datetime(start_ms, unit="ms", utc=True) or frame.index[-1] + pd.Timedelta(milliseconds=bar_ms) != end:
        raise ValueError("Insufficient continuous history for the requested period and warmup")
    frame.attrs.update({"evaluation_start": pd.to_datetime(evaluation_start_ms, unit="ms", utc=True).isoformat(), "evaluation_end": end.isoformat()})
    return frame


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
    base_interval = execution_interval(settings)
    intervals = configured_intervals(settings)
    windows = {**DEFAULT_WINDOWS, "5m": max(DEFAULT_WINDOWS["5m"], 86400 // _interval_seconds(intervals["5m"]) + 1)}
    # One extra longest bucket makes partial initial HTF aggregation harmless.
    longest = max(_interval_seconds(tf) for tf in intervals.values())
    warmup_seconds = max(windows[key] * _interval_seconds(tf) for key, tf in intervals.items()) + longest
    warmup_bars = -(-warmup_seconds // _interval_seconds(base_interval))
    df5 = await fetch_history(md.rest, symbol, days, base_interval=base_interval, warmup_bars=warmup_bars)
    info = None
    if hasattr(md, "ensure_symbol_infos"):
        info = (await md.ensure_symbol_infos([symbol])).get(symbol)
        if info is None:
            raise ValueError("Symbol exchange filters are unavailable")
    report = run_backtest(
        symbol, df5, settings, initial_balance=initial_balance, every_n_bars=every_n_bars,
        base_interval=base_interval, evaluation_start=df5.attrs["evaluation_start"],
        evaluation_end=df5.attrs["evaluation_end"], symbol_info=info,
    )

    row = BacktestResult(
        name=name or f"{symbol} {days}d",
        symbol=symbol,
        timeframe=base_interval,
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
