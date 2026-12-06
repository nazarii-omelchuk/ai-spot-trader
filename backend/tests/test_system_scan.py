"""Error journal + scanner endpoints."""
from __future__ import annotations

from app.models import ErrorLog, SignalRecord, utcnow


async def test_errors_list_and_filter(auth_client):
    from app.database import SessionLocal

    async with SessionLocal() as db:
        db.add_all(
            [
                ErrorLog(level="ERROR", source="bot.runner", message="cycle failed", detail="boom"),
                ErrorLog(level="WARNING", source="strategy", message="insufficient data"),
            ]
        )
        await db.commit()

    resp = await auth_client.get("/api/system/errors")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2
    assert body["items"][0]["message"] == "insufficient data"  # newest first

    only_errors = (await auth_client.get("/api/system/errors", params={"level": "ERROR"})).json()
    assert only_errors["count"] == 1
    assert only_errors["items"][0]["source"] == "bot.runner"
    assert only_errors["items"][0]["detail"] == "boom"


async def test_scan_latest_per_symbol(auth_client):
    from app.database import SessionLocal

    async with SessionLocal() as db:
        db.add_all(
            [
                SignalRecord(symbol="BTCUSDT", direction="NONE", score=40.0, created_at=utcnow()),
                SignalRecord(symbol="BTCUSDT", direction="LONG", score=85.0, created_at=utcnow()),
                SignalRecord(symbol="ETHUSDT", direction="NONE", score=57.0, created_at=utcnow()),
            ]
        )
        await db.commit()

    resp = await auth_client.get("/api/scan/latest")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2  # latest per symbol
    btc = next(i for i in body["items"] if i["symbol"] == "BTCUSDT")
    assert btc["score"] == 85.0  # newest row wins
    # Sorted by score descending.
    scores = [i["score"] for i in body["items"]]
    assert scores == sorted(scores, reverse=True)

    filtered = (await auth_client.get("/api/scan/latest", params={"min_score": 80})).json()
    assert filtered["count"] == 1
    assert filtered["items"][0]["symbol"] == "BTCUSDT"


async def test_scan_never_shows_stablecoins(auth_client):
    """Stable pairs are never traded and must never surface - even stale
    journal rows from before the universe filter existed."""
    from app.database import SessionLocal

    async with SessionLocal() as db:
        db.add_all(
            [
                SignalRecord(symbol="BTCUSDT", direction="LONG", score=85.0, created_at=utcnow()),
                # Stale entries: BFUSDUSDT scored before the watchlist filter,
                # XUSDUSDT from a newer listing missing from the explicit list.
                SignalRecord(symbol="BFUSDUSDT", direction="LONG", score=90.0, created_at=utcnow()),
                SignalRecord(symbol="XUSDUSDT", direction="LONG", score=95.0, created_at=utcnow()),
            ]
        )
        await db.commit()

    resp = await auth_client.get("/api/scan/latest")
    assert resp.status_code == 200
    body = resp.json()
    symbols = {i["symbol"] for i in body["items"]}
    assert symbols == {"BTCUSDT"}


async def test_scan_exposes_strategy_snapshot(auth_client):
    from app.database import SessionLocal

    snapshot = {
        "strategy": "trend_pullback_v1", "phase": "confirmed",
        "candle_time": "2026-11-17T10:00:00", "dip_atr": 1.8,
        "entry_price": 97.0, "stop_loss": 95.0, "take_profit": 103.0,
        "net_rr": 2.4,
    }
    async with SessionLocal() as db:
        db.add(SignalRecord(symbol="BTCUSDT", direction="LONG", score=80,
                            mode="paper", status="generated", indicators=snapshot))
        await db.commit()
    response = await auth_client.get("/api/scan/latest")
    assert response.status_code == 200
    item = response.json()["items"][0]
    for key, value in snapshot.items():
        assert item[key] == value
    assert item["status"] == "generated"
    assert item["mode"] == "paper"
