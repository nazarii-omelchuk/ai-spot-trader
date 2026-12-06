"""Offline integration regressions for per-entry risk and durable signal state."""
from __future__ import annotations

import datetime as dt
import asyncio
from dataclasses import replace

import pytest
from sqlalchemy import func, select

from app.bot.runner import BotRunner
from app.database import SessionLocal
from app.models import Position, SignalRecord, Trade, utcnow
from app.portfolio.manager import PaperPortfolioState, load_paper_state, save_paper_state
from app.schemas import BotSettings
from app.services.settings import get_bot_state
from app.strategy.models import Signal
from tests.test_bot_api import FakeMarketData
from tests.test_risk_manager import sample_symbol_info


class Market(FakeMarketData):
    def __init__(self, bid=100.0, ask=100.0):
        super().__init__()
        self.bid, self.ask = bid, ask

    async def ensure_symbol_infos(self, symbols):
        for symbol in symbols:
            self.symbol_infos[symbol] = replace(sample_symbol_info(), symbol=symbol,
                                                base_asset=symbol.removesuffix("USDT"))

    async def book_ticker(self, symbol):
        return {"bid": self.bid, "ask": self.ask}


class Signals:
    def __init__(self, *, stop=95.0, target=115.0, expired=False):
        self.stop, self.target, self.expired = stop, target, expired
        self.candle = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

    async def analyze_symbol(self, symbol):
        return Signal(symbol=symbol, direction="LONG", score=85, entry_price=100,
            stop_loss=self.stop, take_profit=self.target, atr=10, phase="ready",
            candle_closed_at=self.candle,
            expires_at=self.candle + dt.timedelta(seconds=-1 if self.expired else 900),
            strategy_state={"name": "trend_momentum", "signal_candle_closed_at": self.candle.isoformat()})


async def funded(db, amount=1000):
    await save_paper_state(db, PaperPortfolioState(usdt=amount, initial=1000))


async def test_multiple_candidates_cannot_exceed_position_limit():
    settings = BotSettings()
    runner = BotRunner(Market())
    runner._strategy = Signals()
    runner._watchlist = [f"PAIR{i}USDT" for i in range(6)]
    async with SessionLocal() as db:
        await funded(db, 600)
        for symbol in ("OLD1USDT", "OLD2USDT"):
            db.add(Position(symbol=symbol, mode="paper", status="open", quantity=2,
                entry_price=100, quote_spent=200, remaining_cost_basis=200,
                stop_loss=95, take_profit=115))
        await db.commit()
        await runner._trading.reload_from_db(db)
        await runner._scan_and_trade(db, settings, await get_bot_state(db))
        await db.commit()
        positions = (await db.scalars(select(Position).where(Position.status == "open"))).all()
        assert len(positions) == 3
        signals = (await db.scalars(select(SignalRecord))).all()
        assert sum(s.status == "executed" for s in signals) == 1
        buys = (await db.scalars(select(Trade).where(Trade.side == "BUY"))).all()
        assert len(buys) == 1 and buys[0].signal_id is not None
        assert len(signals) == 6  # one record per candidate, no pre-order duplicate


async def test_multiple_entries_preserve_equity_based_cash_reserve():
    settings = BotSettings()
    settings.risk.max_open_positions = 10
    runner = BotRunner(Market())
    runner._strategy = Signals(stop=99.9, target=102)
    runner._watchlist = [f"PAIR{i}USDT" for i in range(6)]
    async with SessionLocal() as db:
        await funded(db)
        await runner._scan_and_trade(db, settings, await get_bot_state(db))
        await db.commit()
        summary = await runner._summary(db, settings)
        wallet = await load_paper_state(db)
        assert wallet.usdt >= summary.total_value * 0.2 - 1e-6
        assert summary.open_positions == 1


async def test_current_quote_rechecks_rr_instead_of_trusting_signal_price():
    runner = BotRunner(Market(bid=101, ask=101))
    source = Signals(target=112)
    async with SessionLocal() as db:
        await funded(db)
        signal = await source.analyze_symbol("BTCUSDT")
        assert not await runner._open_position(db, BotSettings(), signal)
        assert "Risk/Reward" in signal.reason_text
        assert await db.scalar(select(func.count()).select_from(Trade)) == 0


@pytest.mark.parametrize("bid,ask", [(90, 100), (float("nan"), 100)])
async def test_wide_or_invalid_spread_never_submits_order(bid, ask):
    runner = BotRunner(Market(bid=bid, ask=ask))
    async with SessionLocal() as db:
        await funded(db)
        signal = await Signals().analyze_symbol("BTCUSDT")
        assert not await runner._open_position(db, BotSettings(), signal)
        assert await db.scalar(select(func.count()).select_from(Trade)) == 0


async def test_expired_signal_logged_once_even_after_runner_restart():
    source = Signals(expired=True)
    async with SessionLocal() as db:
        await funded(db)
        for _ in range(2):
            runner = BotRunner(Market())
            runner._strategy = source
            runner._watchlist = ["BTCUSDT"]
            await runner._scan_and_trade(db, BotSettings(), await get_bot_state(db))
            await db.commit()
        assert await db.scalar(select(func.count()).select_from(Trade)) == 0
        signals = (await db.scalars(select(SignalRecord))).all()
        assert len(signals) == 1
        assert "expired" in signals[0].reason
        assert signals[0].indicators["phase"] == "blocked"


async def test_closed_position_cooldown_survives_runner_restart():
    async with SessionLocal() as db:
        await funded(db)
        db.add(Position(symbol="BTCUSDT", mode="paper", status="closed", quantity=0,
            entry_price=100, quote_spent=100, closed_at=utcnow(), pnl=0))
        await db.commit()
        runner = BotRunner(Market())
        signal = await Signals().analyze_symbol("BTCUSDT")
        assert not await runner._open_position(db, BotSettings(), signal)
        assert "cooldown" in signal.reason_text


async def test_current_price_below_dip_low_invalidates_setup_before_stop():
    runner = BotRunner(Market(bid=98, ask=98))
    async with SessionLocal() as db:
        await funded(db)
        signal = await Signals().analyze_symbol("BTCUSDT")
        signal.strategy_state["dip_low"] = 99
        assert not await runner._open_position(db, BotSettings(), signal)
        assert "pullback low" in signal.reason_text


async def test_emergency_is_durable_before_reconciliation_can_fail(monkeypatch):
    runner = BotRunner(Market())

    async def failing_reconcile(db):
        # The flag must already be visible from a separate session here.
        async with SessionLocal() as check:
            assert (await get_bot_state(check)).emergency_stop is True
        raise RuntimeError("offline exchange reconciliation")

    monkeypatch.setattr(runner._trading, "reconcile", failing_reconcile)
    ok, message = await runner.emergency_stop()
    assert not ok and "remains active" in message
    async with SessionLocal() as db:
        state = await get_bot_state(db)
        assert state.emergency_stop is True
        assert state.status == "emergency_stopped"
    restarted = BotRunner(Market())
    assert (await restarted.start())[0] is False


async def test_emergency_closes_independent_positions_after_reconciliation_failure(monkeypatch):
    runner = BotRunner(Market())
    async with SessionLocal() as db:
        await funded(db)
        position = await runner._engine.open_long(db, symbol="ETHUSDT", quote_amount=100,
            market_price=100, stop_loss=95, take_profit=115, symbol_info=None)
        position_id = position.id

    async def failing_reconcile(db):
        raise RuntimeError("another symbol has an unknown order")

    monkeypatch.setattr(runner._trading, "reconcile", failing_reconcile)
    ok, message = await runner.emergency_stop()
    assert not ok and "closed 1 position" in message and "reconciliation required" in message
    async with SessionLocal() as db:
        assert (await db.get(Position, position_id)).status == "closed"
        assert (await get_bot_state(db)).emergency_stop is True


async def test_live_kill_switch_allows_recovery_engine_but_blocks_entry(monkeypatch):
    from app.config import settings as config
    from app.trading.live import LiveEngine

    monkeypatch.setattr(config, "live_trading_enabled", False)
    settings = BotSettings(mode="live")
    runner = BotRunner(Market())
    runner._apply_settings(settings)
    assert isinstance(runner._engine, LiveEngine)
    async with SessionLocal() as db:
        signal = await Signals().analyze_symbol("BTCUSDT")
        assert not await runner._open_position(db, settings, signal)
        assert "disabled" in signal.reason_text


async def test_entry_requires_fresh_valuation_for_existing_positions(monkeypatch):
    runner = BotRunner(Market())

    async def unavailable_price(symbol):
        raise RuntimeError("quote offline")

    monkeypatch.setattr(runner._market, "last_price", unavailable_price)
    async with SessionLocal() as db:
        await funded(db)
        db.add(Position(symbol="ETHUSDT", mode="paper", status="open", quantity=1,
            entry_price=100, quote_spent=100, remaining_cost_basis=100, stop_loss=95, take_profit=115))
        await db.commit()
        signal = await Signals().analyze_symbol("BTCUSDT")
        assert not await runner._open_position(db, BotSettings(), signal)
        assert "Fresh prices missing for ETHUSDT" in signal.reason_text
        assert await db.scalar(select(func.count()).select_from(Trade)) == 0


async def test_settings_request_does_not_swap_a_running_cycle_snapshot():
    runner = BotRunner(Market())
    release = asyncio.Event()
    runner._task = asyncio.create_task(release.wait())
    settings = BotSettings()
    settings.fees.taker_bps = 37
    try:
        await runner.apply_settings(settings)
        assert runner._settings.fees.taker_bps == 10
    finally:
        release.set()
        await runner._task


async def test_live_balance_failure_blocks_valuation_without_second_db_writer(monkeypatch):
    runner = BotRunner(Market())

    async def unavailable_balances():
        raise RuntimeError("offline account endpoint")

    async def forbidden_nested_write(message):
        pytest.fail("Balance failure must not open a nested database writer")

    monkeypatch.setattr(runner._market.rest, "account_balances", unavailable_balances, raising=False)
    monkeypatch.setattr(runner, "_record_error", forbidden_nested_write)
    async with SessionLocal() as db:
        await runner._signal_guard(db, "live", "BTCUSDT")  # holds a write transaction
        with pytest.raises(RuntimeError, match="balance unavailable"):
            await runner._summary(db, BotSettings(mode="live"))
