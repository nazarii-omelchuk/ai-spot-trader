"""Bot settings API + persistence."""
from __future__ import annotations


async def test_get_settings_defaults(auth_client):
    resp = await auth_client.get("/api/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "paper"
    assert data["risk"]["max_open_positions"] == 3
    assert data["risk"]["risk_per_trade_pct"] == 0.75
    assert data["risk"]["max_daily_loss_pct"] == 2.0
    assert data["risk"]["min_risk_reward"] == 2.0
    assert data["risk"]["usdt_reserve_pct"] == 20.0
    assert data["strategy"]["min_signal_score"] == 70.0
    assert data["scanner"]["min_quote_volume_24h"] == 5_000_000.0
    assert data["fees"]["taker_bps"] == 10.0


async def test_update_settings_roundtrip(auth_client):
    current = (await auth_client.get("/api/settings")).json()
    current["risk"]["risk_per_trade_pct"] = 1.0
    current["risk"]["max_open_positions"] = 2
    current["strategy"]["min_signal_score"] = 75.0

    resp = await auth_client.put("/api/settings", json=current)
    assert resp.status_code == 200
    assert resp.json()["risk"]["risk_per_trade_pct"] == 1.0

    reread = (await auth_client.get("/api/settings")).json()
    assert reread["risk"]["max_open_positions"] == 2
    assert reread["strategy"]["min_signal_score"] == 75.0
    assert reread["mode"] == "paper"


async def test_live_mode_rejected(auth_client):
    current = (await auth_client.get("/api/settings")).json()
    current["mode"] = "live"
    resp = await auth_client.put("/api/settings", json=current)
    assert resp.status_code == 400
    assert "/api/bot/mode" in resp.json()["detail"]


async def test_settings_cannot_bypass_live_to_paper_guard(auth_client):
    from app.database import SessionLocal
    from app.schemas import BotSettings
    from app.services.settings import save_bot_settings

    async with SessionLocal() as db:
        await save_bot_settings(db, BotSettings(mode="live"))
    current = (await auth_client.get("/api/settings")).json()
    current["mode"] = "paper"
    response = await auth_client.put("/api/settings", json=current)
    assert response.status_code == 400
    assert (await auth_client.get("/api/settings")).json()["mode"] == "live"


async def test_settings_validation_bounds(auth_client):
    current = (await auth_client.get("/api/settings")).json()
    current["risk"]["risk_per_trade_pct"] = 5.0  # > le=2.0
    resp = await auth_client.put("/api/settings", json=current)
    assert resp.status_code == 422


async def test_pullback_settings_roundtrip_and_validation(auth_client):
    current = (await auth_client.get("/api/settings")).json()
    current["strategy"]["name"] = "trend_pullback_v1"
    current["strategy"]["pullback_min_atr"] = 1.2
    current["fees"]["slippage_bps"] = 8.0
    response = await auth_client.put("/api/settings", json=current)
    assert response.status_code == 200
    saved = (await auth_client.get("/api/settings")).json()
    assert saved["strategy"]["name"] == "trend_pullback_v1"
    assert saved["strategy"]["pullback_min_atr"] == 1.2
    assert saved["fees"]["slippage_bps"] == 8.0
    current["strategy"]["pullback_max_atr"] = 0.5
    assert (await auth_client.put("/api/settings", json=current)).status_code == 422


async def test_unknown_strategy_rejected(auth_client):
    current = (await auth_client.get("/api/settings")).json()
    current["strategy"]["name"] = "does_not_exist"
    assert (await auth_client.put("/api/settings", json=current)).status_code == 422


async def test_settings_require_auth(client):
    assert (await client.get("/api/settings")).status_code == 401
    assert (await client.put("/api/settings", json={})).status_code == 401


async def test_concurrent_settings_save_cannot_undo_mode_switch(auth_client, monkeypatch):
    import asyncio
    from app.api import settings as settings_api
    from app.config import settings as app_config

    monkeypatch.setattr(app_config, "live_trading_enabled", True)
    armed = await auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": "I UNDERSTAND"})
    assert armed.json()["status"] == "armed"
    body = (await auth_client.get("/api/settings")).json()
    body["risk"]["risk_per_trade_pct"] = 1.0
    entered, release = asyncio.Event(), asyncio.Event()
    original = settings_api.save_bot_settings
    async def delayed_save(db, value):
        entered.set()
        await release.wait()
        return await original(db, value)
    monkeypatch.setattr(settings_api, "save_bot_settings", delayed_save)
    saving = asyncio.create_task(auth_client.put("/api/settings", json=body))
    await asyncio.wait_for(entered.wait(), 2)
    switching = asyncio.create_task(auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": "I UNDERSTAND"}))
    try:
        try:
            await asyncio.wait_for(asyncio.shield(switching), 0.1)
        except asyncio.TimeoutError:
            pass
    finally:
        release.set()
    saved, switched = await asyncio.gather(saving, switching)
    assert saved.status_code == 200
    assert switched.json()["status"] == "switched"
    assert (await auth_client.get("/api/settings")).json()["mode"] == "live"
    assert (await auth_client.get("/api/bot/status")).json()["state"]["mode"] == "live"
