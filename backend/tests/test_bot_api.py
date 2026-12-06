"""Bot control API + runner lifecycle with a fake market data service."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.bot.runner import BotRunner, set_runner, try_get_runner
from app.models import Position, Trade
from app.portfolio.manager import PaperPortfolioState, save_paper_state


class FakeMarketData:
    """Offline stand-in for MarketDataService (runner never touches network)."""

    def __init__(self) -> None:
        self.symbol_infos: dict[str, object] = {}
        self.calls: list[str] = []
        self.rest = self

    async def ensure_symbol_infos(self, symbols: list[str]) -> None:
        self.calls.append(f"ensure:{','.join(symbols)}")
        from tests.test_risk_manager import sample_symbol_info
        for symbol in symbols:
            self.symbol_infos[symbol] = sample_symbol_info()

    async def book_ticker(self, symbol: str):
        return {"bid": 100.0, "ask": 100.0}

    async def ticker_24h(self):
        return []

    async def start_stream(self, symbols: list[str]) -> None:
        self.calls.append(f"stream:{','.join(symbols)}")

    async def last_price(self, symbol: str) -> float:
        return 100.0

    async def close(self) -> None:
        self.calls.append("close")


@pytest_asyncio.fixture
async def runner():
    from app.services import runtime

    bot = BotRunner(FakeMarketData())
    set_runner(bot)
    runtime.set_market_data(bot._market)  # noqa: SLF001 — /api/positions price quotes
    yield bot
    if bot.is_running:
        await bot.stop()
    set_runner(None)
    runtime.set_market_data(None)


@pytest_asyncio.fixture
async def funded_balance():
    from app.database import SessionLocal

    async with SessionLocal() as db:
        await save_paper_state(db, PaperPortfolioState(usdt=10_000.0, initial=10_000.0))
    yield


async def test_bot_status_before_runner_init(auth_client):
    resp = await auth_client.get("/api/bot/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["loop_alive"] is False
    assert body["state"]["status"] in {"stopped", "running"}
    assert body["live_trading_enabled"] is False


async def test_start_stop_lifecycle(auth_client, runner):
    resp = await auth_client.post("/api/bot/start")
    assert resp.status_code == 200, resp.text
    assert resp.json()["message"] == "Bot started"
    assert runner.is_running

    status = (await auth_client.get("/api/bot/status")).json()
    assert status["loop_alive"] is True
    assert status["state"]["status"] == "running"
    assert status["state"]["mode"] == "paper"

    resp = await auth_client.post("/api/bot/stop")
    assert resp.status_code == 200
    assert runner.is_running is False
    status = (await auth_client.get("/api/bot/status")).json()
    assert status["loop_alive"] is False
    assert status["state"]["status"] == "stopped"


async def test_start_twice_conflicts(auth_client, runner):
    assert (await auth_client.post("/api/bot/start")).status_code == 200
    resp = await auth_client.post("/api/bot/start")
    assert resp.status_code == 409
    assert (await auth_client.post("/api/bot/stop")).status_code == 200


async def test_stop_when_not_running_conflicts(auth_client, runner):
    resp = await auth_client.post("/api/bot/stop")
    assert resp.status_code == 409


async def test_live_mode_blocked_without_flag(auth_client, runner):
    from app.database import SessionLocal
    from app.models import BotState

    async with SessionLocal() as db:
        from app.services.settings import get_bot_state

        state = await get_bot_state(db)
        state.mode = "live"
        await db.commit()

    resp = await auth_client.post("/api/bot/start")
    assert resp.status_code == 400
    assert "LIVE_TRADING_ENABLED" in resp.json()["detail"]
    assert runner.is_running is False


async def test_emergency_flow_closes_positions(auth_client, runner, funded_balance):
    from app.database import SessionLocal

    async with SessionLocal() as db:
        position = Position(
            symbol="TESTUSDT", mode="paper", status="open",
            quantity=10.0, entry_price=100.0, quote_spent=1000.0,
            stop_loss=95.0, take_profit=110.0, reason_open="test",
        )
        db.add(position)
        await db.commit()

    resp = await auth_client.post("/api/bot/emergency")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert "closed 1 position" in body["message"]
    assert runner.is_running is False

    async with SessionLocal() as db:
        row = await db.get(Position, position.id)
        assert row.status == "closed"
        assert row.reason_close == "EMERGENCY STOP"
        sells = (await db.scalars(select(Trade).where(Trade.position_id == row.id, Trade.side == "SELL"))).all()
        assert len(sells) == 1

    status = (await auth_client.get("/api/bot/status")).json()
    assert status["state"]["emergency_stop"] is True
    assert status["state"]["status"] == "emergency_stopped"

    # Starting while emergency is active is blocked.
    resp = await auth_client.post("/api/bot/start")
    assert resp.status_code == 409
    assert "Emergency" in resp.json()["detail"]

    # Clear -> can start and stop again.
    resp = await auth_client.post("/api/bot/emergency-clear")
    assert resp.status_code == 200
    status = (await auth_client.get("/api/bot/status")).json()
    assert status["state"]["emergency_stop"] is False
    assert (await auth_client.post("/api/bot/start")).status_code == 200
    assert (await auth_client.post("/api/bot/stop")).status_code == 200


async def test_emergency_clear_without_emergency_conflicts(auth_client, runner):
    resp = await auth_client.post("/api/bot/emergency-clear")
    assert resp.status_code == 409


class FakeStrategy:
    """Deterministic signal source for the end-to-end cycle test.

    SL 95 / TP 112 on entry 100: raw RR 2.4 — survives the fees-aware RR gate
    ((112-100-0.3)/5 = 2.34 >= 2.0).
    """

    def __init__(self) -> None:
        from app.strategy.models import Signal

        self.signal = Signal(
            symbol="TESTUSDT", direction="LONG", score=85.0,
            entry_price=100.0, stop_loss=95.0, take_profit=112.0, atr=0.5,
        )

    def update_settings(self, settings) -> None:  # pragma: no cover - trivial
        pass

    async def analyze_symbol(self, symbol: str):
        if symbol == "TESTUSDT":
            return self.signal
        return None


class WeakStrategy(FakeStrategy):
    def __init__(self) -> None:
        super().__init__()
        from app.strategy.models import Signal

        self.signal = Signal(
            symbol="TESTUSDT", direction="LONG", score=55.0,
            entry_price=100.0, stop_loss=95.0, take_profit=112.0,
        )


async def test_cycle_opens_position_on_strong_signal(auth_client, runner, funded_balance):
    runner._strategy = FakeStrategy()  # noqa: SLF001 — test injection
    runner._watchlist = ["TESTUSDT"]  # noqa: SLF001
    runner._last_watchlist_refresh = 1e12  # never refresh via network  # noqa: SLF001

    resp = await auth_client.post("/api/bot/start")
    assert resp.status_code == 200, resp.text

    status = {}
    for _ in range(60):  # wait for the first cycle to fill (async task)
        await asyncio.sleep(0.05)
        status = (await auth_client.get("/api/bot/status")).json()
        if status["open_positions"] == 1 and status["total_signals"] >= 1:
            break
    assert status["open_positions"] == 1, status
    assert status["total_signals"] >= 1
    # The order transaction commits before its successful signal record.
    # Once visible, only one executed record must correspond to the fill.
    signal_rows = (await auth_client.get("/api/signals")).json()["items"]
    assert sum(item["status"] == "executed" for item in signal_rows) == 1

    positions = (await auth_client.get("/api/positions")).json()
    assert positions["count"] == 1
    pos = positions["items"][0]
    assert pos["symbol"] == "TESTUSDT"
    assert pos["entry_price"] == pytest.approx(100.05)  # 100 * 1.0005 slippage
    assert pos["stop_loss"] == 95.0
    assert pos["current_price"] == 100.0

    trades = (await auth_client.get("/api/trades")).json()
    assert trades["count"] == 1
    assert trades["items"][0]["side"] == "BUY"
    assert trades["items"][0]["reason"].startswith("signal 85")

    assert (await auth_client.post("/api/bot/stop")).status_code == 200
    assert runner.is_running is False

    # Manual close through the API (runner is stopped -> fresh engine used).
    resp = await auth_client.post(f"/api/positions/{pos['id']}/close")
    assert resp.status_code == 200, resp.text
    closed = resp.json()["position"]
    assert closed["status"] == "closed"
    closed_row = (await auth_client.get("/api/positions", params={"status": "closed"})).json()
    assert closed_row["count"] == 1
    assert closed_row["items"][0]["pnl"] is not None


async def test_weak_signal_recorded_but_not_executed(auth_client, runner, funded_balance):
    runner._strategy = WeakStrategy()  # noqa: SLF001
    runner._watchlist = ["TESTUSDT"]  # noqa: SLF001
    runner._last_watchlist_refresh = 1e12  # noqa: SLF001

    assert (await auth_client.post("/api/bot/start")).status_code == 200
    for _ in range(40):
        await asyncio.sleep(0.05)
        status = (await auth_client.get("/api/bot/status")).json()
        if status["total_signals"] >= 1:
            break
    assert (await auth_client.post("/api/bot/stop")).status_code == 200

    status = (await auth_client.get("/api/bot/status")).json()
    assert status["open_positions"] == 0
    # 55 >= 50 -> recorded for analytics, but below min_score 70 -> not executed.
    assert status["total_signals"] >= 1
