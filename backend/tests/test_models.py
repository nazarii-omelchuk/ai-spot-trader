"""Database models: persistence of trades, positions, signals, snapshots, errors."""
from __future__ import annotations

from sqlalchemy import select

from app.database import SessionLocal
from app.models import (
    EquitySnapshot,
    ErrorLog,
    Position,
    SignalRecord,
    Trade,
    utcnow,
)
from app.services.settings import get_bot_settings, get_bot_state, save_bot_settings
from app.schemas import BotSettings


async def test_position_and_trade_roundtrip():
    async with SessionLocal() as db:
        db.add(Position(
            symbol="BTCUSDT", mode="paper", quantity=0.001, entry_price=50000.0,
            quote_spent=50.0, fees_paid=0.05, stop_loss=49000.0, take_profit=54000.0,
            status="open", reason_open="signal score 85",
        ))
        db.add(Trade(
            symbol="BTCUSDT", side="BUY", order_type="MARKET", quantity=0.001,
            price=50000.0, quote_quantity=50.0, fee=0.05, fee_asset="BTC",
            mode="paper", status="FILLED", reason="open long",
        ))
        await db.commit()

        positions = (await db.scalars(select(Position).where(Position.status == "open"))).all()
        assert len(positions) == 1
        assert positions[0].symbol == "BTCUSDT"
        assert positions[0].stop_loss == 49000.0

        trades = (await db.scalars(select(Trade))).all()
        assert len(trades) == 1
        assert trades[0].side == "BUY"
        assert trades[0].executed_at is not None


async def test_signal_and_snapshot_roundtrip():
    async with SessionLocal() as db:
        db.add(SignalRecord(
            symbol="ETHUSDT", direction="LONG", score=82.5, timeframe="5m",
            mode="paper", indicators={"rsi": 55.1, "ema9": 2000.0},
            reason="trend+momentum", status="generated",
        ))
        db.add(EquitySnapshot(
            mode="paper", total_value=100.5, usdt_balance=95.0,
            unrealized_pnl=0.5, realized_pnl=5.0,
        ))
        await db.commit()

        signals = (await db.scalars(select(SignalRecord))).all()
        assert len(signals) == 1
        assert signals[0].indicators["rsi"] == 55.1

        snapshots = (await db.scalars(select(EquitySnapshot))).all()
        assert len(snapshots) == 1
        assert snapshots[0].total_value == 100.5


async def test_error_log_roundtrip():
    async with SessionLocal() as db:
        db.add(ErrorLog(level="ERROR", source="exchange", message="connection lost", detail="timeout"))
        await db.commit()
        rows = (await db.scalars(select(ErrorLog))).all()
        assert len(rows) == 1
        assert rows[0].source == "exchange"


async def test_bot_settings_defaults_and_update():
    async with SessionLocal() as db:
        settings = await get_bot_settings(db)
        assert settings.mode == "paper"
        assert settings.risk.max_open_positions == 3

        settings.risk.risk_per_trade_pct = 0.5
        await save_bot_settings(db, settings)
        reread = await get_bot_settings(db)
        assert reread.risk.risk_per_trade_pct == 0.5


async def test_bot_state_singleton():
    async with SessionLocal() as db:
        state = await get_bot_state(db)
        assert state.status == "stopped"
        assert state.emergency_stop is False

        state.status = "running"
        state.last_sync_at = utcnow()
        await db.commit()

        reread = await get_bot_state(db)
        assert reread.status == "running"


async def test_settings_model_dump_json_serializable():
    dump = BotSettings().model_dump()
    assert isinstance(dump, dict)
    assert dump["mode"] == "paper"
