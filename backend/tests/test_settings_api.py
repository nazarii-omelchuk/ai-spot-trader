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
    assert "Live trading is disabled" in resp.json()["detail"]


async def test_settings_validation_bounds(auth_client):
    current = (await auth_client.get("/api/settings")).json()
    current["risk"]["risk_per_trade_pct"] = 5.0  # > le=2.0
    resp = await auth_client.put("/api/settings", json=current)
    assert resp.status_code == 422


async def test_settings_require_auth(client):
    assert (await client.get("/api/settings")).status_code == 401
    assert (await client.put("/api/settings", json={})).status_code == 401
