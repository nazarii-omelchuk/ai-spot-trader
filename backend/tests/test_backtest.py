"""Backtest engine: deterministic walk-forward checks on synthetic data."""
from __future__ import annotations

import pandas as pd
import pytest

from app.backtest.engine import resample_ohlcv, run_backtest
from app.schemas import BotSettings

# Smaller timeframes/windows keep the test dataset small while exercising the
# same code paths (4h-slot = 60min, evaluated every 2nd-3rd bar for speed).
TEST_TF_RULES = {"15m": "15min", "1h": "30min", "4h": "1h"}
TEST_WINDOWS = {"5m": 220, "15m": 80, "1h": 80, "4h": 55}


def build_ohlcv(
    closes: list[float],
    start: str = "2026-01-01",
    freq: str = "5min",
    vol_base: float = 1000.0,
) -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(closes), freq=freq, tz="UTC")
    rows = []
    prev = closes[0]
    for i, c in enumerate(closes):
        o = prev
        high = max(o, c) * 1.0005
        low = min(o, c) * 0.9995
        rows.append({"open": o, "high": high, "low": low, "close": c, "volume": vol_base})
        prev = c
    df = pd.DataFrame(rows, index=idx)
    df.index.name = "open_time"
    return df


def uptrend_closes(n: int, base: float = 100.0, up: float = 0.0012, down: float = 0.0010) -> list[float]:
    """RSI ~60 staircase uptrend (same construction as the strategy tests)."""
    closes: list[float] = []
    price = base
    pattern = (1, 0, 1, 0, 1)
    for i in range(n):
        price *= 1 + (up if pattern[i % 5] else -down)
        closes.append(price)
    return closes


def downtrend_closes(n: int, base: float = 100.0) -> list[float]:
    closes: list[float] = []
    price = base
    pattern = (0, 1, 0, 1, 0)
    for i in range(n):
        price *= 1 + (0.0010 if pattern[i % 5] else -0.0012)
        closes.append(price)
    return closes


def run(df5: pd.DataFrame, settings: BotSettings | None = None, every_n_bars: int = 2):
    settings = settings or BotSettings()
    settings.strategy.trend_timeframe = "30m"
    settings.strategy.regime_timeframe = "1h"
    return run_backtest(
        "TESTUSDT",
        df5,
        settings,
        initial_balance=100.0,
        every_n_bars=every_n_bars,
        windows=TEST_WINDOWS,
        tf_rules=TEST_TF_RULES,
    )


def test_resample_ohlcv_aggregation():
    idx = pd.date_range("2026-01-01", periods=6, freq="5min")
    df = pd.DataFrame(
        {
            "open": [1, 2, 3, 4, 5, 6],
            "high": [2, 3, 4, 5, 6, 7],
            "low": [0.5, 1, 2, 3, 4, 5],
            "close": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5],
            "volume": [10, 20, 30, 40, 50, 60],
        },
        index=idx,
    )
    out = resample_ohlcv(df, "15min")
    assert len(out) == 2
    first, second = out.iloc[0], out.iloc[1]
    assert first["open"] == 1 and first["close"] == 3.5
    assert first["high"] == 4 and first["low"] == 0.5
    assert first["volume"] == 60
    assert second["open"] == 4 and second["close"] == 6.5
    assert second["volume"] == 150


def test_uptrend_produces_profitable_trades():
    df = build_ohlcv(uptrend_closes(1800))
    report = run(df, every_n_bars=2)
    assert report.total_trades >= 1
    assert report.signals_generated >= 1
    assert report.final_equity == pytest.approx(100.0 + sum(t["pnl"] for t in report.trades), abs=1e-6)
    # A sustained uptrend with SL/TP 1:2 should not lose money overall here.
    assert report.total_return_pct > 0
    assert report.wins >= 1
    # Equity curve sampled and monotonic bookkeeping
    assert len(report.equity_curve) >= 2
    assert report.equity_curve[-1]["v"] == pytest.approx(report.final_equity, abs=1e-6)


def test_no_lookahead_entry_fill():
    df = build_ohlcv(uptrend_closes(1000))
    report = run(df, every_n_bars=1)
    assert report.trades
    trade = report.trades[0]
    entry_time = pd.Timestamp(trade["entry_time"])
    # The entry bar is the one AFTER the decision bar; fill = open*(1+slippage).
    fill_open = float(df.loc[entry_time, "open"])
    assert trade["entry_price"] == pytest.approx(fill_open * 1.0005, abs=1e-8)
    # The decision bar is the previous one — its close must differ from the fill
    # (i.e. the engine did not fill at the signal bar's own price).
    decision_close = float(df.loc[entry_time - pd.Timedelta("5min"), "close"])
    assert decision_close != pytest.approx(trade["entry_price"], rel=1e-9)


def test_take_profit_hit_math():
    """Craft a dataset whose first signal is followed by a straight rise to TP."""
    closes = uptrend_closes(700)
    # After the warmup, add a strong impulse so the first position rides to TP.
    price = closes[-1]
    for _ in range(400):
        price *= 1.004
        closes.append(price)
    df = build_ohlcv(closes)
    report = run(df, every_n_bars=1)
    tp_trades = [t for t in report.trades if t["reason"] == "take profit"]
    assert tp_trades, "expected at least one take-profit exit"
    t = tp_trades[0]
    # SELL fill = TP*(1-slippage); pnl = proceeds*(1-fee) - quote.
    expected_exit = t["take_profit"] * 0.9995
    assert t["exit_price"] == pytest.approx(expected_exit, abs=1e-6)
    expected_pnl = (
        (t["quantity"] * expected_exit) * 0.999 - t["quote_amount"]
    )
    assert t["pnl"] == pytest.approx(expected_pnl, abs=1e-6)
    assert t["pnl"] > 0


def test_stop_loss_hit_math():
    """Uptrend then a crash: some positions must exit via stop loss."""
    closes = uptrend_closes(1000)
    price = closes[-1]
    for _ in range(250):
        price *= 0.996
        closes.append(price)
    df = build_ohlcv(closes)
    report = run(df, every_n_bars=1)
    sl_trades = [t for t in report.trades if t["reason"] in ("stop loss", "trailing stop")]
    assert sl_trades, "expected at least one stop-loss exit after the crash"
    assert report.losses >= 1
    assert report.profit_factor is not None


def test_downtrend_no_trades_or_losers_only():
    df = build_ohlcv(downtrend_closes(1400))
    report = run(df, every_n_bars=3)
    # No long entries on a falling market — or, at worst, blocked/losing few.
    assert report.final_equity <= 100.0 + 1e-6
    assert all(t["pnl"] <= 0 for t in report.trades) or report.total_trades == 0


def test_metrics_consistency():
    df = build_ohlcv(uptrend_closes(1800))
    report = run(df, every_n_bars=2)
    assert report.wins + report.losses == report.total_trades
    if report.total_trades:
        assert report.win_rate_pct == pytest.approx(report.wins / report.total_trades * 100.0, abs=0.1)
    assert report.total_return_pct == pytest.approx(
        (report.final_equity - report.initial_balance) / report.initial_balance * 100.0, abs=5e-4
    )
    assert report.max_drawdown_pct >= 0
    # params echo the settings
    assert report.params["min_signal_score"] == 70.0
    assert report.params["fee_bps"] == 10.0


def test_insufficient_data_returns_empty_report():
    df = build_ohlcv(uptrend_closes(150))
    report = run(df)
    assert report.bars_analyzed == 0
    assert report.total_trades == 0
    assert report.final_equity == 100.0
    assert report.params.get("error") == "insufficient data"


def test_equity_curve_capped():
    df = build_ohlcv(uptrend_closes(1800))
    report = run(df, every_n_bars=2)
    assert len(report.equity_curve) <= 500 + 2


def test_flat_market_no_trades():
    """Perfectly flat prices never trigger a signal."""
    n = 1400
    df = build_ohlcv([100.0 + (0.0001 if i % 2 else -0.0001) for i in range(n)])
    report = run(df, every_n_bars=5)
    assert report.total_trades == 0
    assert report.total_return_pct == 0.0
