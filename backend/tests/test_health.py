"""Health + system status endpoints."""
from __future__ import annotations


async def test_health_is_public(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["app"] == "AI Spot Trader"
    assert data["version"]
    assert data["time"]


async def test_system_status_requires_auth(client):
    resp = await client.get("/api/system/status")
    assert resp.status_code == 401


async def test_system_status_ok(auth_client):
    resp = await auth_client.get("/api/system/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["database"] == "ok"
    assert data["paper_mode"] is True
    assert data["live_trading_enabled"] is False
    assert data["bot"]["status"] == "stopped"
    assert data["bot"]["mode"] == "paper"
    assert data["uptime_seconds"] >= 0
    assert data["binance_configured"] is True  # keys set by the test env fixture
