"""Strategy Engine: multi-timeframe scoring on synthetic candle frames."""
from __future__ import annotations

import pandas as pd
import pytest

from app.schemas import BotSettings
from app.strategy.engine import StrategyEngine, compute_signal


def make_frame(
    n: int,
    base: float = 100.0,
    up: float = 0.0012,
    down: float = 0.0010,
    pattern: tuple[int, ...] = (1, 0, 1, 0, 1),
    vol_base: float = 1000.0,
    last_vol_mult: float = 2.0,
    freq: str = "5min",
) -> pd.DataFrame:
    """Deterministic OHLCV frame: repeated up/down pattern with wicks.

    Equal-step up/down pattern gives a stable Wilder RSI (up*3 vs down*2 per
    5 bars -> RSI ~= 60) while still netting an uptrend for EMA ordering.
    """
    closes: list[float] = []
    price = base
    for i in range(n):
        step = up if pattern[i % len(pattern)] else -down
        price *= 1 + step
        closes.append(price)

    idx = pd.date_range("2026-01-01 00:00", periods=n, freq=freq)
    rows = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else base
        high = max(o, c) * 1.0004
        low = min(o, c) * 0.9996
        vol = vol_base * (last_vol_mult if i == n - 1 else 1.0)
        rows.append({"open": o, "high": high, "low": low, "close": c, "volume": vol})
    return pd.DataFrame(rows, index=idx)


def uptrend_frames() -> dict[str, pd.DataFrame]:
    """Verified to score 73 (LONG) with default BotSettings (RSI ~64)."""
    return {
        "5m": make_frame(300),
        "15m": make_frame(250, up=0.00144, down=0.0012, freq="15min"),
        "1h": make_frame(250, up=0.00192, down=0.0016, freq="1h"),
        "4h": make_frame(80, up=0.0036, down=0.003, freq="4h"),
    }


def test_healthy_uptrend_produces_long():
    sig = compute_signal("TESTUSDT", uptrend_frames(), BotSettings())
    assert sig is not None
    assert sig.direction == "LONG"
    assert sig.score >= 70.0
    assert sig.components["trend"] == 25.0
    assert sig.stop_loss is not None and sig.take_profit is not None
    assert sig.stop_loss < sig.entry_price < sig.take_profit
    assert sig.risk_reward > 2.0
    assert sig.net_rr == pytest.approx(2.0, abs=0.002)


def test_downtrend_produces_no_signal():
    frames = {
        "5m": make_frame(300, up=0.0010, down=0.0012, pattern=(0, 1, 0, 1, 0)),
        "15m": make_frame(250, up=0.0012, down=0.00144, pattern=(0, 1, 0, 1, 0), freq="15min"),
        "1h": make_frame(250, up=0.0016, down=0.00192, pattern=(0, 1, 0, 1, 0), freq="1h"),
        "4h": make_frame(80, up=0.003, down=0.0036, pattern=(0, 1, 0, 1, 0), freq="4h"),
    }
    sig = compute_signal("TESTUSDT", frames, BotSettings())
    assert sig is not None
    assert sig.direction == "NONE"
    assert "trend/momentum not confirmed" in sig.reasons


def test_overbought_rsi_veto():
    # 4 up / 1 down equal steps -> Wilder RSI ~= 80 (above 70, below anomaly 90).
    frames = {
        "5m": make_frame(300, up=0.0006, down=0.0006, pattern=(1, 1, 1, 1, 0)),
        "15m": make_frame(250, up=0.0008, down=0.0008, pattern=(1, 1, 1, 1, 0), freq="15min"),
        "1h": make_frame(250, up=0.001, down=0.001, pattern=(1, 1, 1, 1, 0), freq="1h"),
        "4h": make_frame(80, up=0.002, down=0.002, pattern=(1, 1, 1, 1, 0), freq="4h"),
    }
    sig = compute_signal("TESTUSDT", frames, BotSettings())
    assert sig is not None
    assert sig.direction == "NONE"
    assert "RSI overbought" in sig.reasons
    assert sig.components.get("rsi", 0.0) == 0.0


def test_anomaly_spike_candle_vetoes_signal():
    frames = uptrend_frames()
    last = frames["5m"].index[-1]
    close = float(frames["5m"]["close"].iloc[-1])
    frames["5m"].loc[last, "high"] = close * 1.05
    frames["5m"].loc[last, "low"] = close * 0.95
    sig = compute_signal("TESTUSDT", frames, BotSettings())
    assert sig is not None
    assert sig.direction == "NONE"
    assert any(r.startswith("anomaly:") for r in sig.reasons)
    assert sig.components == {}  # veto happens before scoring


def test_min_signal_score_gate():
    settings = BotSettings()
    settings.strategy.min_signal_score = 95.0
    sig = compute_signal("TESTUSDT", uptrend_frames(), settings)
    assert sig is not None
    assert sig.direction == "NONE"
    assert any("score" in r and "95" in r for r in sig.reasons)


def test_insufficient_data_returns_none():
    frames = uptrend_frames()
    short = {tf: df.iloc[:30] for tf, df in frames.items()}
    assert compute_signal("TESTUSDT", short, BotSettings()) is None
    # Missing timeframe key is handled the same way.
    assert compute_signal("TESTUSDT", {"5m": frames["5m"]}, BotSettings()) is None


class FakeCandleCache:
    def __init__(self, frames: dict[str, pd.DataFrame]) -> None:
        self._frames = frames

    async def get(self, symbol: str, timeframe: str, limit: int | None = None) -> pd.DataFrame:
        if timeframe not in self._frames:
            raise KeyError(timeframe)
        df = self._frames[timeframe]
        return df if limit is None else df.iloc[-limit:]


class FakeMarketData:
    def __init__(self, frames: dict[str, pd.DataFrame] | None = None) -> None:
        self.candles = FakeCandleCache(frames or {})


async def test_analyze_symbol_uses_all_timeframes():
    engine = StrategyEngine(FakeMarketData(uptrend_frames()), BotSettings())
    sig = await engine.analyze_symbol("TESTUSDT")
    assert sig is not None
    assert sig.direction == "LONG"


async def test_analyze_symbol_swallows_data_errors():
    class BrokenCache:
        async def get(self, symbol: str, timeframe: str, limit: int | None = None):
            raise RuntimeError("exchange down")

    class BrokenMarket:
        candles = BrokenCache()

    engine = StrategyEngine(BrokenMarket(), BotSettings())
    assert await engine.analyze_symbol("TESTUSDT") is None
