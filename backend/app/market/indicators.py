"""Technical indicators — own verified implementations (numpy/pandas).

All functions take/return ``pandas.Series`` (or DataFrame for multi-output) and
align results to the input index. Values at the beginning of the lookback
window are NaN (insufficient data).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential Moving Average (adjust=False => classic EMA recursion)."""
    if period <= 0:
        raise ValueError("period must be positive")
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period, min_periods=period).mean()


def _wilder_average(series: pd.Series, period: int) -> pd.Series:
    """SMA seed over the first full period, then Wilder's causal recursion."""
    initial = series.rolling(period, min_periods=period).mean()
    positions = np.flatnonzero(initial.notna().to_numpy())
    if not len(positions):
        return pd.Series(np.nan, index=series.index, dtype=float)
    first = int(positions[0])
    seeded = series.astype(float).copy()
    seeded.iloc[:first] = np.nan
    seeded.iloc[first] = initial.iloc[first]
    return seeded.ewm(alpha=1.0 / period, adjust=False, min_periods=1).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """RSI with Wilder's exponential smoothing (alpha = 1/period).

    Edge cases: gains without losses => 100; losses without gains => 0;
    a completely flat window => 50 (neutral).
    Values inside the initial lookback window are NaN.
    """
    if period <= 1:
        raise ValueError("period must be > 1")
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = _wilder_average(gain, period)
    avg_loss = _wilder_average(loss, period)

    result = pd.Series(np.nan, index=series.index)
    rs = avg_gain / avg_loss
    standard = 100.0 - 100.0 / (1.0 + rs)
    valid = avg_gain.notna() & avg_loss.notna()

    has_loss = valid & (avg_loss > 0)
    result[has_loss] = standard[has_loss]
    result[valid & (avg_loss == 0)] = 100.0
    result[valid & (avg_loss == 0) & (avg_gain == 0)] = 50.0
    result[valid & (avg_gain == 0) & (avg_loss > 0)] = 0.0
    return result


def macd(
    series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> pd.DataFrame:
    """MACD line, signal line and histogram."""
    ema_fast = ema(series, fast)
    ema_slow = ema(series, slow)
    line = ema_fast - ema_slow
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    hist = line - sig
    return pd.DataFrame({"macd": line, "signal": sig, "histogram": hist})


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev_close = close.shift(1)
    ranges = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    )
    return ranges.max(axis=1)


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average True Range with Wilder's smoothing."""
    if period <= 0:
        raise ValueError("period must be positive")
    tr = true_range(high, low, close)
    return _wilder_average(tr, period)


def bollinger(series: pd.Series, period: int = 20, num_std: float = 2.0) -> pd.DataFrame:
    middle = sma(series, period)
    std = series.rolling(window=period, min_periods=period).std(ddof=0)
    return pd.DataFrame(
        {
            "upper": middle + num_std * std,
            "middle": middle,
            "lower": middle - num_std * std,
        }
    )


def vwap(df: pd.DataFrame, daily_anchor: bool = True) -> pd.Series:
    """VWAP = cum(typical_price * volume) / cum(volume).

    ``df`` needs columns: high, low, close, volume and a UTC DatetimeIndex.
    With ``daily_anchor`` the accumulation resets at each UTC day boundary
    (standard intraday VWAP behaviour).
    """
    for col in ("high", "low", "close", "volume"):
        if col not in df.columns:
            raise ValueError(f"vwap requires column '{col}'")
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    pv = typical * df["volume"]
    if daily_anchor and isinstance(df.index, pd.DatetimeIndex):
        day = df.index.floor("1D")
        group = pv.groupby(day).cumsum()
        vol = df["volume"].groupby(day).cumsum()
    else:
        group = pv.cumsum()
        vol = df["volume"].cumsum()
    return group / vol.replace(0.0, np.nan)


def volume_sma(volume: pd.Series, period: int = 20) -> pd.Series:
    return sma(volume, period)


def price_change_pct(series: pd.Series, periods: int) -> float | None:
    """Percent change between the last value and `periods` bars ago."""
    if len(series) <= periods or periods <= 0:
        return None
    prev = float(series.iloc[-(periods + 1)])
    if prev == 0.0:
        return None
    return (float(series.iloc[-1]) - prev) / prev * 100.0
