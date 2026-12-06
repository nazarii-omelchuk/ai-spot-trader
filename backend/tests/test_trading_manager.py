"""Trading Manager: SL/TP/trailing lifecycle and restart recovery."""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models import Position, Trade
from app.trading.manager import TradingManager
from app.trading.paper import PaperEngine


@pytest_asyncio.fixture
async def db():
    from app.database import SessionLocal

    async with SessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def manager(db):
    return TradingManager(PaperEngine(), mode="paper")


async def make_position(db, **overrides) -> Position:
    row = Position(
        symbol="TESTUSDT",
        mode="paper",
        status="open",
        quantity=10.0,
        entry_price=100.0,
        quote_spent=1000.0,
        stop_loss=95.0,
        take_profit=110.0,
        initial_risk=5.0,
        reason_open="test",
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def test_reload_from_db_recovers_open_positions(db, manager):
    await make_position(db)
    await make_position(db, symbol="ETHUSDT")
    await make_position(db, status="closed")          # ignored
    await make_position(db, mode="live")              # other mode ignored

    count = await manager.reload_from_db(db)
    assert count == 2
    assert len(manager.positions) == 2
    assert manager.open_symbols() == {"TESTUSDT", "ETHUSDT"}


async def test_stop_loss_triggers_close(db, manager):
    position = await make_position(db)
    manager.register(position)

    # Above SL: nothing happens.
    assert await manager.on_price_tick(db, "TESTUSDT", 95.4) is None
    # At/below SL: closed with reason.
    closed = await manager.on_price_tick(db, "TESTUSDT", 94.9)
    assert closed is not None
    assert closed.status == "closed"
    assert closed.reason_close == "stop loss"
    assert closed.pnl < 0
    assert closed.id not in manager.positions

    db_position = await db.get(Position, closed.id)
    assert db_position.status == "closed"
    sell = (
        await db.scalars(select(Trade).where(Trade.position_id == closed.id, Trade.side == "SELL"))
    ).one()
    assert sell.reason == "stop loss"


async def test_take_profit_triggers_close(db, manager):
    position = await make_position(db)
    manager.register(position)

    closed = await manager.on_price_tick(db, "TESTUSDT", 110.5)
    assert closed is not None
    assert closed.reason_close == "take profit"
    assert closed.pnl > 0


async def test_emergency_continues_after_one_position_fails_and_session_rolls_back(db):
    first = await make_position(db)
    first_id = first.id
    second = await make_position(db, symbol="ETHUSDT")
    second_id = second.id
    class FailingOneEngine(PaperEngine):
        async def close_position(self, db, position, market_price, reason="manual close", **kwargs):
            if position.symbol == "TESTUSDT":
                raise RuntimeError("first exchange order unresolved")
            return await super().close_position(db, position, market_price, reason, **kwargs)
    manager = TradingManager(FailingOneEngine())
    results = await manager.close_all(db, {"TESTUSDT": 100, "ETHUSDT": 110}, "emergency stop")
    assert [position.id for position in results] == [second_id]
    remaining = await db.get(Position, first_id)
    assert remaining.status == "open" and "unresolved" in remaining.execution_error


async def test_price_tick_ignores_other_symbols(db, manager):
    position = await make_position(db)
    manager.register(position)
    assert await manager.on_price_tick(db, "OTHERUSDT", 1.0) is None
    assert position.id in manager.positions
    assert position.status == "open"


async def test_trailing_stop_activates_after_1r_and_ratchets(db, manager):
    position = await make_position(db)
    manager.register(position)

    # +1R (entry 100 + initial risk 5): activates, stop = 105.5 - 2*5 = 95.5.
    await manager.on_price_tick(db, "TESTUSDT", 105.5)
    assert position.trailing_active is True
    assert position.stop_loss == pytest.approx(95.5)

    # New high ratchets the stop up using the ORIGINAL risk (not the shrunk one).
    await manager.on_price_tick(db, "TESTUSDT", 107.0)
    assert position.stop_loss == pytest.approx(97.0)

    # Dip below the trailed stop -> closed near 96.9: better than the hard SL at 95.
    closed = await manager.on_price_tick(db, "TESTUSDT", 96.9)
    assert closed is not None
    assert closed.reason_close == "trailing stop"
    hard_sl_pnl = (95.0 * 0.9995 * 0.999) * 10.0 - 1000.0  # ~= -51.4
    assert closed.pnl == pytest.approx((96.9 * 0.9995 * 0.999) * 10.0 - 1000.0, abs=1e-6)
    assert closed.pnl > hard_sl_pnl  # trailing locked in a smaller loss


async def test_legacy_original_risk_is_frozen_once_before_trailing(db, manager):
    """Legacy rows with an unmoved stop initialize risk once, never shrink it."""
    position = await make_position(db, initial_risk=None)
    manager.register(position)

    await manager.on_price_tick(db, "TESTUSDT", 105.5)  # activates, stop 95.5
    await manager.on_price_tick(db, "TESTUSDT", 107.0)  # original risk remains 5
    assert position.trailing_active is True
    assert position.stop_loss == pytest.approx(97.0)
    assert position.initial_risk == pytest.approx(5.0)


async def test_close_manual(db, manager):
    position = await make_position(db)
    manager.register(position)

    closed = await manager.close_manual(db, position.id, 102.0)
    assert closed is not None
    assert closed.status == "closed"
    assert closed.reason_close == "manual close"
    # Second manual close attempt: position no longer tracked.
    assert await manager.close_manual(db, position.id, 102.0) is None


async def test_close_all(db, manager):
    p1 = await make_position(db)
    p2 = await make_position(db, symbol="ETHUSDT")
    manager.register(p1)
    manager.register(p2)

    closed_list = await manager.close_all(db, {"TESTUSDT": 99.0, "ETHUSDT": 50.0}, "test flatten")
    assert {p.id for p in closed_list} == {p1.id, p2.id}
    assert manager.positions == {}


async def test_close_all_without_price_leaves_position_open(db, manager):
    p1 = await make_position(db)
    p2 = await make_position(db, symbol="ETHUSDT")
    manager.register(p1)
    manager.register(p2)

    closed_list = await manager.close_all(db, {"TESTUSDT": 99.0}, "partial flatten")
    assert [p.id for p in closed_list] == [p1.id]
    assert set(manager.positions) == {p2.id}
    still_open = await db.get(Position, p2.id)
    assert still_open.status == "open"
