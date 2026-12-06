"""Mode switching and manual liquidation must never simulate live execution."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.database import SessionLocal
from app.models import OrderIntent, Position
from app.schemas import BotSettings
from app.services.settings import get_bot_state, save_bot_settings


@pytest.mark.parametrize("target", ["paper", "live"])
@pytest.mark.parametrize("blocker", ["open", "dust", "pending", "running"])
async def test_both_mode_directions_require_clear_state(auth_client, monkeypatch, target, blocker):
    from app.api import bot
    monkeypatch.setattr(bot, "try_get_runner", lambda: None)
    monkeypatch.setattr(bot.settings, "live_trading_enabled", True)
    current = "live" if target == "paper" else "paper"
    async with SessionLocal() as db:
        await save_bot_settings(db, BotSettings(mode=current))
        state = await get_bot_state(db)
        state.mode = current
        if blocker in {"open", "dust"}:
            db.add(Position(symbol="BTCUSDT", mode=current, quantity=0.000001,
                entry_price=100, quote_spent=0.0001,
                protection_status="dust" if blocker == "dust" else "active"))
        elif blocker == "pending":
            db.add(OrderIntent(client_order_id="test-unknown", active_key="live:BUY:BTCUSDT",
                               symbol="BTCUSDT", side="BUY", status="unknown"))
        else:
            state.status = "running"
        await db.commit()
    response = await auth_client.post("/api/bot/mode", json={"mode": target, "confirm": "I UNDERSTAND"})
    assert response.status_code == 409, response.text
    assert (await auth_client.get("/api/settings")).json()["mode"] == current


@pytest.mark.parametrize("partial", [False, True])
async def test_manual_live_close_after_restart_uses_live_engine(auth_client, monkeypatch, partial):
    from app.api import trading
    from app.trading.live import LiveEngine
    from app.trading.paper import PaperEngine

    monkeypatch.setattr(trading, "try_get_runner", lambda: None)
    market = SimpleNamespace(rest=object(), last_price=AsyncMock(return_value=110.0))
    monkeypatch.setattr(trading, "try_get_market_data", lambda: market)
    # This is deliberately false: disabling BUYs must not prevent liquidation.
    from app.config import settings
    assert settings.live_trading_enabled is False
    calls = []
    async def reconcile(self, db):
        pytest.fail("Unrelated uncertain orders must not block liquidation; close_position reconciles its linked orders")
    async def sell(self, db, position, price, **kwargs):
        assert self._rest is market.rest
        calls.append((position.mode, price))
        position.quantity = 0.2 if partial else 0
        position.remaining_cost_basis = 20 if partial else 0
        position.realized_pnl = 8 if partial else 10
        position.protection_status = "dust" if partial else "none"
        position.status = "open" if partial else "closed"
        await db.commit()
        return position
    async def forbidden(*args, **kwargs):
        pytest.fail("Live position reached PaperEngine")
    monkeypatch.setattr(LiveEngine, "reconcile_pending", reconcile)
    monkeypatch.setattr(LiveEngine, "close_position", sell)
    monkeypatch.setattr(PaperEngine, "close_position", forbidden)
    async with SessionLocal() as db:
        position = Position(symbol="BTCUSDT", mode="live", quantity=1, entry_price=100,
                            quote_spent=100, remaining_cost_basis=100)
        db.add(position)
        await db.commit()
        position_id = position.id
    response = await auth_client.post(f"/api/positions/{position_id}/close")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == ("partial" if partial else "ok")
    assert data["position"]["status"] == ("open" if partial else "closed")
    assert data["position"]["unrealized_pnl"] == pytest.approx(2 if partial else 0)
    assert calls == [("live", 110.0)]


async def test_missing_quote_is_not_presented_as_entry_price(auth_client, monkeypatch):
    from app.api import trading
    monkeypatch.setattr(trading, "try_get_market_data", lambda: SimpleNamespace(last_price=AsyncMock(side_effect=RuntimeError("offline"))))
    async with SessionLocal() as db:
        db.add(Position(symbol="BTCUSDT", mode="paper", quantity=1, entry_price=100, quote_spent=100))
        await db.commit()
    response = await auth_client.get("/api/positions")
    item = response.json()["items"][0]
    assert item["current_price"] is None
    assert item["unrealized_pnl"] is None
    assert item["price_available"] is False
