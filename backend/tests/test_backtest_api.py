"""Backtest API endpoints with a mocked market data service."""
from __future__ import annotations

import time

import pytest

from app.exchange.client import Kline
from app.services import runtime


class FakeRest:
    """Returns bounded, closed flat candles with complete HTF warmup."""

    def __init__(self, n_bars: int = 600) -> None:
        self.n_bars = n_bars
        self.calls = 0

    async def klines(self, symbol, interval, limit=500, start_time=None, end_time=None):
        self.calls += 1
        step = 60_000 if interval == "1m" else 300_000
        end = end_time or int(time.time() * 1000)
        start = start_time if start_time is not None else end // step * step - limit * step
        bars = []
        price = 100.0
        for i in range(min(limit, (end - start + 1) // step)):
            bars.append(
                Kline(
                    open_time=start + i * step,
                    open=round(price, 6),
                    high=round(price * 1.001, 6),
                    low=round(price * 0.999, 6),
                    close=round(price * 1.0005, 6),
                    volume=1000.0,
                    close_time=start + i * step + step - 1,
                    quote_volume=1_000_000.0,
                    trades=100,
                )
            )
        return bars


class FakeMarketData:
    def __init__(self) -> None:
        self.rest = FakeRest()


@pytest.fixture
def fake_md(monkeypatch):
    md = FakeMarketData()
    monkeypatch.setattr(runtime, "_market_data", md, raising=False)
    return md


async def test_backtest_run_persists_result(auth_client, fake_md):
    resp = await auth_client.post(
        "/api/backtest/run",
        json={"symbol": "TESTUSDT", "days": 1, "every_n_bars": 20, "name": "api-test"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] > 0
    assert body["symbol"] == "TESTUSDT"
    assert body["name"] == "api-test"
    metrics = body["metrics"]
    assert metrics["bars_analyzed"] == 288
    # Warmup is excluded from the requested one-day evaluation interval.
    assert body["params"]["warmup_bars"] >= 250 * 48
    assert body["params"]["engine_version"] == "causal_ohlcv_v2"
    assert metrics["total_trades"] == 0
    assert metrics["total_return_pct"] == 0.0
    assert len(body["equity_curve"]) >= 2
    assert fake_md.rest.calls >= 1

    listed = (await auth_client.get("/api/backtest/results")).json()
    assert listed["count"] == 1
    assert listed["items"][0]["id"] == body["id"]
    assert listed["items"][0]["metrics"]["total_trades"] == 0
    # List strips the heavy payload.
    assert "trades" not in listed["items"][0]["metrics"]
    assert "equity_curve" not in listed["items"][0]["metrics"]

    single = await auth_client.get(f"/api/backtest/results/{body['id']}")
    assert single.status_code == 200
    detail = single.json()
    assert detail["params"]["every_n_bars"] == 20
    # Detail returns the full persisted payload.
    assert len(detail["equity_curve"]) >= 2
    assert "trades" in detail
    assert detail["metrics"]["total_trades"] == 0

    deleted = await auth_client.delete(f"/api/backtest/results/{body['id']}")
    assert deleted.status_code == 200
    gone = await auth_client.get(f"/api/backtest/results/{body['id']}")
    assert gone.status_code == 404


async def test_backtest_run_without_market_data(auth_client, monkeypatch):
    monkeypatch.setattr(runtime, "_market_data", None, raising=False)
    resp = await auth_client.post("/api/backtest/run", json={"symbol": "TESTUSDT"})
    assert resp.status_code == 503
    assert "Market data offline" in resp.json()["detail"]


async def test_backtest_run_validation(auth_client, fake_md):
    resp = await auth_client.post("/api/backtest/run", json={"symbol": "BAD!", "days": 5})
    assert resp.status_code == 422  # pattern mismatch
    resp = await auth_client.post("/api/backtest/run", json={"symbol": "BTCUSDT", "days": 500})
    assert resp.status_code == 422  # days > 90


async def test_backtest_results_empty(auth_client):
    resp = await auth_client.get("/api/backtest/results")
    assert resp.status_code == 200
    assert resp.json() == {"count": 0, "items": []}


async def test_backtest_result_404(auth_client):
    resp = await auth_client.get("/api/backtest/results/999")
    assert resp.status_code == 404
