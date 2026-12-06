"""Indicator unit tests against hand-computed reference values."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.market import indicators as ind


def test_ema_known_values():
    # EMA(span=3, adjust=False): alpha=2/(3+1)=0.5, seeded with the first data point.
    series = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    result = ind.ema(series, 3)
    assert result.iloc[:2].isna().all()  # masked by min_periods
    alpha = 2.0 / (3 + 1)
    e = 1.0
    expected = [e]
    for value in series.iloc[1:]:
        e = e + (value - e) * alpha
        expected.append(e)
    for i, exp in enumerate(expected[2:], start=2):
        assert result.iloc[i] == pytest.approx(exp, abs=1e-9)


def test_ema_constant_series():
    series = pd.Series([10.0] * 10)
    result = ind.ema(series, 5)
    assert result.dropna().round(9).eq(10.0).all()


def test_rsi_bounds_and_directions():
    rising = pd.Series(np.linspace(100, 200, 40))
    r = ind.rsi(rising)
    assert r.iloc[-1] == pytest.approx(100.0)  # no losses
    falling = pd.Series(np.linspace(200, 100, 40))
    r2 = ind.rsi(falling)
    assert r2.iloc[-1] == pytest.approx(0.0)  # no gains
    # bounded [0, 100] on noisy data
    rng = np.random.default_rng(42)
    noisy = pd.Series(100 + rng.normal(0, 1, 200).cumsum())
    r3 = ind.rsi(noisy)
    valid = r3.dropna()
    assert ((valid >= 0) & (valid <= 100)).all()
    assert r3.iloc[:14].isna().all()  # lookback window is NaN
    assert r3.iloc[14:].notna().all()


def test_macd_structure():
    rng = np.random.default_rng(1)
    series = pd.Series(100 + rng.normal(0, 1, 100).cumsum())
    frame = ind.macd(series)
    assert list(frame.columns) == ["macd", "signal", "histogram"]
    valid = frame.dropna()
    assert len(valid) > 50
    # histogram = macd - signal
    assert (valid["histogram"] - (valid["macd"] - valid["signal"])).abs().max() < 1e-9


def test_atr_constant_range():
    # high=102, low=100, close=101 constant -> TR always 2 (prev_close diff 0)
    n = 30
    high = pd.Series([102.0] * n)
    low = pd.Series([100.0] * n)
    close = pd.Series([101.0] * n)
    result = ind.atr(high, low, close, 14)
    assert result.dropna().round(9).eq(2.0).all()


def test_true_range_includes_gaps():
    high = pd.Series([10.0, 12.0])
    low = pd.Series([9.0, 10.0])
    close = pd.Series([9.5, 11.0])
    tr = ind.true_range(high, low, close)
    assert tr.iloc[0] == 1.0
    assert tr.iloc[1] == max(2.0, abs(12 - 9.5), abs(10 - 9.5)) == 2.5


def test_bollinger_contains_price_and_width():
    rng = np.random.default_rng(7)
    series = pd.Series(100 + rng.normal(0, 2, 100))
    frame = ind.bollinger(series, 20, 2.0)
    valid = frame.dropna()
    assert len(valid) == 81
    assert (valid["upper"] > valid["middle"]).all()
    assert (valid["middle"] > valid["lower"]).all()
    # middle == SMA20 of last window
    last_sma = series.iloc[-20:].mean()
    assert valid["middle"].iloc[-1] == pytest.approx(last_sma)


def test_vwap_matches_manual_computation():
    index = pd.date_range("2026-01-01", periods=4, freq="5min", tz="UTC")
    df = pd.DataFrame(
        {
            "high": [11.0, 12.0, 13.0, 14.0],
            "low": [9.0, 10.0, 11.0, 12.0],
            "close": [10.0, 11.0, 12.0, 13.0],
            "volume": [2.0, 2.0, 2.0, 2.0],
        },
        index=index,
    )
    result = ind.vwap(df, daily_anchor=False)
    typical = (df["high"] + df["low"] + df["close"]) / 3
    assert result.iloc[0] == pytest.approx(typical.iloc[0])
    assert result.iloc[-1] == pytest.approx(typical.mean())


def test_vwap_daily_anchor_resets():
    index = pd.to_datetime(
        ["2026-01-01T23:55", "2026-01-01T23:59", "2026-01-02T00:05", "2026-01-02T00:10"],
        utc=True,
    )
    df = pd.DataFrame(
        {
            "high": [10.0, 12.0, 30.0, 32.0],
            "low": [8.0, 10.0, 28.0, 30.0],
            "close": [9.0, 11.0, 29.0, 31.0],
            "volume": [10.0, 10.0, 10.0, 10.0],
        },
        index=index,
    )
    result = ind.vwap(df, daily_anchor=True)
    # day 1: vwap == mean(9, 11) = 10; day 2 first bar == 29 (resets)
    assert result.iloc[1] == pytest.approx(10.0)
    assert result.iloc[2] == pytest.approx(29.0)


def test_volume_sma():
    volume = pd.Series([1.0, 2.0, 3.0, 4.0])
    result = ind.volume_sma(volume, 2)
    assert result.iloc[1] == pytest.approx(1.5)
    assert result.iloc[3] == pytest.approx(3.5)


def test_price_change_pct():
    series = pd.Series([100.0, 110.0, 121.0])
    assert ind.price_change_pct(series, 2) == pytest.approx(21.0)
    assert ind.price_change_pct(series, 5) is None


def test_wilder_seed_and_recursive_updates_match_manual_reference():
    closes = pd.Series([100., 104., 102., 105., 101., 103.])
    # First three deltas: gains [4,0,3], losses [0,2,0].
    gain, loss = 7 / 3, 2 / 3
    expected = 100 - 100 / (1 + gain / loss)
    result = ind.rsi(closes, period=3)
    assert result.iloc[3] == pytest.approx(expected)
    gain, loss = (gain * 2 + 0) / 3, (loss * 2 + 4) / 3
    assert result.iloc[4] == pytest.approx(100 - 100 / (1 + gain / loss))
    tr = pd.Series([1., 4., 7., 2., 5.])
    average = ind._wilder_average(tr, 3)
    assert average.iloc[2] == 4
    assert average.iloc[3] == pytest.approx((4 * 2 + 2) / 3)


def test_flat_rsi_is_neutral_and_indicators_are_prefix_invariant():
    assert ind.rsi(pd.Series([100.] * 30)).iloc[-1] == 50
    series = pd.Series([100 + i % 7 - (i % 3) for i in range(80)], dtype=float)
    changed = series.copy()
    changed.iloc[60:] *= 5
    for indicator in (ind.rsi, ind.ema, lambda s, p: ind.atr(s + 1, s - 1, s, p)):
        before = indicator(series, 14)
        pd.testing.assert_series_equal(before.iloc[:60], indicator(changed, 14).iloc[:60])
        pd.testing.assert_series_equal(before.iloc[:60], indicator(series.iloc[:60], 14))
