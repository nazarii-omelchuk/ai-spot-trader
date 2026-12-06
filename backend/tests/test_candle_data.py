"""Closed candle boundary, continuity and pagination regressions."""
from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from app.backtest.service import fetch_history
from app.exchange.client import Kline
from app.market.data import CandleCache, MarketDataService, validate_candles


def frame(n=4):
    return pd.DataFrame({"open": 100., "high": 101., "low": 99., "close": 100., "volume": 1.},
                        index=pd.date_range("2026-01-01", periods=n, freq="5min", tz="UTC"))


def test_closed_candles_only_at_exact_boundary():
    source = frame()
    result = validate_candles(source, "5m", as_of="2026-01-01T00:12:00Z")
    assert list(result.index) == list(source.index[:2])
    assert result.attrs["closed_through"] == "2026-01-01T00:10:00+00:00"
    assert len(validate_candles(source, "5m", as_of="2026-01-01T00:15:00Z")) == 3


@pytest.mark.parametrize("invalid", ["duplicate", "gap", "alignment", "nan", "range"])
def test_invalid_candle_history_is_rejected(invalid):
    source = frame()
    if invalid == "duplicate":
        source = pd.concat([source, source.iloc[:1]])
    elif invalid == "gap":
        source = source.drop(source.index[1])
    elif invalid == "alignment":
        source.index += pd.Timedelta("1min")
    elif invalid == "nan":
        source.iloc[1, 0] = float("nan")
    else:
        source.iloc[1, source.columns.get_loc("high")] = 50.
    with pytest.raises(ValueError):
        validate_candles(source, "5m", as_of="2026-01-02T00:00:00Z")


class FakeRest:
    def __init__(self, end_ms):
        self.end_ms = end_ms
        self.calls = []
    async def klines(self, symbol, interval, limit=500, start_time=None, end_time=None):
        step = 60_000 if interval == "1m" else 300_000
        end = self.end_ms if end_time is None else end_time + 1
        start = end // step * step - limit * step if start_time is None else start_time
        self.calls.append((interval, limit, start_time, end_time))
        return [Kline(t, 100., 101., 99., 100., 1., t + step - 1, 100., 1)
                for t in range(start, min(start + limit * step, end), step)]


async def test_history_bounds_exclude_warmup_and_incomplete_current_bar():
    end = int(pd.Timestamp("2026-01-02T00:02:00Z").timestamp() * 1000)
    rest = FakeRest(end)
    result = await fetch_history(rest, "TESTUSDT", 1, base_interval="5m", warmup_bars=250, end_ms=end)
    assert len(result) == 288 + 250
    assert result.attrs["evaluation_start"] == "2026-01-01T00:00:00+00:00"
    assert result.attrs["evaluation_end"] == "2026-01-02T00:00:00+00:00"
    assert all(call[3] == int(pd.Timestamp("2026-01-02T00:00:00Z").timestamp() * 1000) - 1 for call in rest.calls)


async def test_cache_fetches_full_day_for_one_minute_anomaly_window():
    end = int(pd.Timestamp.now(tz="UTC").floor("min").timestamp() * 1000)
    rest = FakeRest(end)
    cache = CandleCache(rest)
    result = await cache.get("TESTUSDT", "1m", 1441)
    assert len(result) == 1441
    assert len(rest.calls) == 2
    assert result.index[-1] - result.index[0] == pd.Timedelta(days=1)
    await cache.get("TESTUSDT", "1m", 1441)
    assert len(rest.calls) == 2


async def test_other_symbol_messages_cannot_refresh_stale_price():
    class PriceRest:
        async def price(self, _symbol):
            return 105.
    service = MarketDataService(rest=PriceRest(), candles=None)
    service.stream = SimpleNamespace(prices={"TESTUSDT": 1.}, price_received_at={"TESTUSDT": 0.},
                                     status=SimpleNamespace(last_message_at=pd.Timestamp.now(tz="UTC").timestamp()))
    assert await service.last_price("TESTUSDT") == 105.
