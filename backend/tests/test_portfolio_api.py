"""Portfolio summary, equity snapshots and signal journal endpoints."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import EquitySnapshot, Position, SignalRecord, utcnow
from app.portfolio.manager import PaperPortfolioState, save_paper_state


async def seed_portfolio(db) -> None:
    await save_paper_state(db, PaperPortfolioState(usdt=9_500.0, initial=10_000.0))
    db.add_all(
        [
            Position(
                symbol="TESTUSDT", mode="paper", status="open",
                quantity=10.0, entry_price=100.0, quote_spent=1_000.0,
                stop_loss=95.0, take_profit=110.0, reason_open="test",
            ),
            Position(
                symbol="TESTUSDT", mode="paper", status="closed",
                quantity=10.0, entry_price=100.0, quote_spent=1_000.0,
                stop_loss=95.0, take_profit=110.0, pnl=-50.0,
                reason_open="test", reason_close="stop loss", closed_at=utcnow(),
            ),
        ]
    )
    await db.commit()


async def test_portfolio_summary_math(auth_client):
    from app.database import SessionLocal

    async with SessionLocal() as db:
        await seed_portfolio(db)

    resp = await auth_client.get("/api/portfolio/summary")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # No market data in tests → open position valued at entry price (10 * 100 = 1000).
    assert body["usdt_balance"] == pytest.approx(9_500.0)
    assert body["open_positions_value"] == pytest.approx(1_000.0)
    assert body["total_value"] == pytest.approx(10_500.0)
    assert body["unrealized_pnl"] == pytest.approx(0.0)
    assert body["realized_pnl"] == pytest.approx(-50.0)
    assert body["realized_pnl_today"] == pytest.approx(-50.0)
    assert body["roi_pct"] == pytest.approx(5.0)
    assert body["open_positions"] == 1
    assert body["total_trades"] == 1
    assert body["win_rate_pct"] == pytest.approx(0.0)
    # drawdown vs peak snapshot (none yet → peak = max(total, initial) = 10_500)
    assert body["drawdown_pct"] == pytest.approx(0.0)


async def test_portfolio_summary_without_market_data(auth_client):
    """Fresh DB with no state → defaults, not a 500."""
    resp = await auth_client.get("/api/portfolio/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["usdt_balance"] == pytest.approx(100.0)
    assert body["total_trades"] == 0
    assert body["win_rate_pct"] is None


async def test_equity_curve_order_and_capping(auth_client):
    from app.database import SessionLocal

    async with SessionLocal() as db:
        for i in range(12):
            db.add(
                EquitySnapshot(
                    mode="paper", total_value=10_000.0 + i * 10.0,
                    usdt_balance=9_500.0, unrealized_pnl=i * 10.0,
                    realized_pnl=0.0,
                )
            )
        await db.commit()

    resp = await auth_client.get("/api/portfolio/equity", params={"limit": 10})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 10  # newest 10
    values = [item["total"] for item in body["items"]]
    # Oldest → newest ordering.
    assert values == sorted(values)
    assert values[0] == pytest.approx(10_020.0)  # 12 seeded, dropped 2 oldest
    assert values[-1] == pytest.approx(10_110.0)


async def test_signals_list_and_filters(auth_client):
    from app.database import SessionLocal

    async with SessionLocal() as db:
        db.add_all(
            [
                SignalRecord(
                    symbol="BTCUSDT", direction="LONG", score=85.0,
                    timeframe="5m", mode="paper", status="generated",
                    reason="LONG score 85",
                ),
                SignalRecord(
                    symbol="ETHUSDT", direction="NONE", score=40.0,
                    timeframe="5m", mode="paper", status="rejected",
                    reason="trend/momentum not confirmed",
                ),
            ]
        )
        await db.commit()

    resp = await auth_client.get("/api/signals")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2
    # Newest first.
    assert body["items"][0]["symbol"] == "ETHUSDT"

    resp = await auth_client.get("/api/signals", params={"min_score": 70})
    body = resp.json()
    assert body["count"] == 1
    assert body["items"][0]["symbol"] == "BTCUSDT"
    assert body["items"][0]["score"] == pytest.approx(85.0)

    resp = await auth_client.get("/api/signals", params={"symbol": "ethusdt"})
    body = resp.json()
    assert body["count"] == 1
    assert body["items"][0]["direction"] == "NONE"


async def test_signals_empty(auth_client):
    rows = (await auth_client.get("/api/signals")).json()
    assert rows == {"count": 0, "items": []}
