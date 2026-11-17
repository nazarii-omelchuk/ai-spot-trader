"""PHASE 7: live trading gates - double confirmation + environment kill-switch."""
from __future__ import annotations

import pytest

from app.config import settings as app_config
from app.services.confirm import CONFIRM_PHRASE


async def _mode(client) -> str:
    resp = await client.get("/api/bot/status")
    return resp.json()["state"]["mode"]


def _enable_live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_config, "live_trading_enabled", True)


async def test_switch_to_live_blocked_without_env_flag(auth_client):
    """Default env: LIVE_TRADING_ENABLED=false -> the switch is refused outright."""
    resp = await auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": CONFIRM_PHRASE})
    assert resp.status_code == 400
    assert "LIVE_TRADING_ENABLED" in resp.json()["detail"]


async def test_switch_to_live_requires_exact_phrase(auth_client, monkeypatch):
    _enable_live(monkeypatch)
    resp = await auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": "yes sure"})
    assert resp.status_code == 400
    assert "I UNDERSTAND" in resp.json()["detail"]

    # Empty confirm -> same refusal.
    resp = await auth_client.post("/api/bot/mode", json={"mode": "live"})
    assert resp.status_code == 400

    # Still paper.
    state = (await auth_client.get("/api/bot/status")).json()
    assert await _mode(auth_client) == "paper"


async def test_double_confirmation_flow(auth_client, monkeypatch):
    """Call 1 arms, call 2 within TTL executes the switch."""
    _enable_live(monkeypatch)

    first = await auth_client.post(
        "/api/bot/mode", json={"mode": "live", "confirm": CONFIRM_PHRASE}
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "armed"
    assert body["confirmation_required"] is True
    # Mode unchanged so far.
    state = (await auth_client.get("/api/bot/status")).json()
    assert await _mode(auth_client) == "paper"

    second = await auth_client.post(
        "/api/bot/mode", json={"mode": "live", "confirm": CONFIRM_PHRASE}
    )
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "switched"
    assert second.json()["mode"] == "live"

    state = (await auth_client.get("/api/bot/status")).json()
    assert await _mode(auth_client) == "live"
    assert state["live_trading_enabled"] is True


async def test_switch_back_to_paper_needs_no_confirmation(auth_client, monkeypatch):
    _enable_live(monkeypatch)
    first = await auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": CONFIRM_PHRASE})
    assert first.json()["status"] == "armed"
    second = await auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": CONFIRM_PHRASE})
    assert second.json()["status"] == "switched"

    back = await auth_client.post("/api/bot/mode", json={"mode": "paper"})
    assert back.status_code == 200, back.text
    assert back.json()["status"] == "switched"
    state = (await auth_client.get("/api/bot/status")).json()
    assert await _mode(auth_client) == "paper"

    # A stale armed confirmation was cleared by the switch.
    third = await auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": CONFIRM_PHRASE})
    assert third.json()["status"] == "armed"


async def test_settings_put_cannot_enter_live(auth_client, monkeypatch):
    """Risk params may be edited in live mode, but mode itself only via /bot/mode."""
    _enable_live(monkeypatch)
    resp = await auth_client.put("/api/settings", json={"mode": "live"})
    assert resp.status_code == 400
    assert "/api/bot/mode" in resp.json()["detail"]


async def test_live_switch_blocked_with_open_positions(auth_client, monkeypatch):
    from app.database import SessionLocal
    from app.models import Position

    _enable_live(monkeypatch)
    async with SessionLocal() as db:
        db.add(
            Position(
                symbol="BTCUSDT", mode="paper", status="open",
                quantity=0.01, entry_price=50_000.0, quote_spent=500.0,
                stop_loss=49_000.0, take_profit=52_000.0, reason_open="test",
            )
        )
        await db.commit()

    first = await auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": CONFIRM_PHRASE})
    # Gates run before the confirmation flow - open positions refuse immediately.
    assert first.status_code == 409
    assert "positions" in first.json()["detail"]

    second = await auth_client.post("/api/bot/mode", json={"mode": "live", "confirm": CONFIRM_PHRASE})
    assert second.status_code == 409
    assert "positions" in second.json()["detail"]

    assert await _mode(auth_client) == "paper"
