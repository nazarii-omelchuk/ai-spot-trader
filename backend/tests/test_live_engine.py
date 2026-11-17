"""PHASE 7: LiveEngine on a stubbed Binance REST - real fill bookkeeping."""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.exchange.client import BinanceAPIError
from app.exchange.filters import FilterError, SymbolInfo
from app.models import Position, Setting, Trade
from app.trading.live import LiveEngine, LiveOrderError, parse_market_fill


@pytest_asyncio.fixture
async def db():
    from app.database import SessionLocal

    async with SessionLocal() as session:
        yield session


def _info(step: str = "0.001", min_qty: str = "0.001", min_notional: str = "10") -> SymbolInfo:
    return SymbolInfo(
        symbol="TESTUSDT", status="TRADING", base_asset="TEST", quote_asset="USDT",
        tick_size=0.01, step_size=float(step), min_qty=float(min_qty),
        max_qty=1_000_000.0, min_notional=float(min_notional),
    )


def _buy_fill_response() -> dict:
    # 1000 USDT quoted order fills 9.9 TEST at ~101.0101 with 0.0099 TEST fee.
    return {
        "symbol": "TESTUSDT",
        "status": "FILLED",
        "executedQty": "9.90000000",
        "cummulativeQuoteQty": "1000.00000000",
        "fills": [
            {"price": "101.0101", "qty": "9.9", "commission": "0.0099", "commissionAsset": "TEST"}
        ],
    }


def _sell_fill_response(proceeds: str = "1089.00000000", qty: str = "9.89") -> dict:
    return {
        "symbol": "TESTUSDT",
        "status": "FILLED",
        "executedQty": qty,
        "cummulativeQuoteQty": proceeds,
        "fills": [
            {"price": "110.0", "qty": qty, "commission": "1.089", "commissionAsset": "USDT"}
        ],
    }


class StubRest:
    def __init__(self, buy_response: dict, sell_response: dict | None = None) -> None:
        self.buy_response = buy_response
        self.sell_response = sell_response
        self.calls: list[tuple[str, str, float]] = []

    async def place_market_order(self, symbol: str, side: str, quantity: float) -> dict:
        self.calls.append((symbol, side, quantity))
        return self.buy_response if side == "BUY" else self.sell_response

    async def exchange_info(self, symbols: list[str]) -> dict:
        return {s: _info() for s in symbols}


class FailingRest(StubRest):
    async def place_market_order(self, symbol: str, side: str, quantity: float) -> dict:
        raise BinanceAPIError(400, -2010, "Account has insufficient balance")


async def _open(db, engine: LiveEngine, quote: float = 1000.0):
    return await engine.open_long(
        db,
        symbol="TESTUSDT",
        quote_amount=quote,
        market_price=101.0,
        stop_loss=95.0,
        take_profit=115.0,
        symbol_info=_info(),
        reason="test live open",
        mode="live",
    )


async def test_live_open_uses_real_fill_data(db):
    engine = LiveEngine(StubRest(_buy_fill_response()), fee_bps=10.0)
    position = await _open(db, engine)

    # Fill price from the REAL response: 1000 / 9.9 (not price*(1+slippage)).
    assert position.entry_price == pytest.approx(1000.0 / 9.9, rel=1e-6)
    assert position.quantity == pytest.approx(9.9 - 0.0099)  # fee in base reduced
    assert position.quote_spent == pytest.approx(1000.0)
    assert position.fees_paid == pytest.approx(0.0099 * (1000.0 / 9.9), rel=1e-6)
    assert position.mode == "live"
    assert position.initial_risk == pytest.approx(position.entry_price - 95.0)

    # Paper wallet untouched by live fills (row may not even exist yet).
    setting = await db.scalar(select(Setting).where(Setting.key == "portfolio_paper"))
    if setting is not None:
        assert setting.value["usdt"] == 100.0

    trades = (await db.scalars(select(Trade))).all()
    assert len(trades) == 1
    assert trades[0].side == "BUY"
    assert trades[0].fee_asset == "TEST"
    assert trades[0].quantity == pytest.approx(9.9)

    # LOT_SIZE rounding applied to the quoted order: 1000/101 = 9.90099 -> 9.900.
    assert engine._rest.calls == [("TESTUSDT", "BUY", 9.9)]  # noqa: SLF001


async def test_live_open_notional_gate(db):
    engine = LiveEngine(StubRest(_buy_fill_response()))
    with pytest.raises(FilterError):
        await engine.open_long(
            db,
            symbol="TESTUSDT",
            quote_amount=5.0,  # notional 5/101*0.049*101 = 4.949 < minNotional 100
            market_price=101.0,
            stop_loss=95.0,
            take_profit=115.0,
            symbol_info=_info(min_notional="100"),
            mode="live",
        )


async def test_live_open_failed_order_creates_nothing(db):
    engine = LiveEngine(FailingRest(_buy_fill_response()))
    with pytest.raises(BinanceAPIError):
        await _open(db, engine)

    assert (await db.scalars(select(Position))).all() == []
    assert (await db.scalars(select(Trade))).all() == []


async def test_live_close_real_proceeds_pnl(db):
    stub = StubRest(_buy_fill_response(), _sell_fill_response())
    engine = LiveEngine(stub, fee_bps=10.0)
    position = await _open(db, engine, quote=1000.0)

    closed = await engine.close_position(db, position, market_price=110.0, reason="take profit")

    assert closed.status == "closed"
    assert closed.reason_close == "take profit"
    # SELL quantity re-rounded down to step 0.001: 9.9 - 0.0099 = 9.8901 -> 9.89.
    assert stub.calls[-1] == ("TESTUSDT", "SELL", 9.89)
    # pnl = real proceeds 1089 - USDT fee 1.089 - quote spent 1000.
    assert closed.pnl == pytest.approx(1089.0 - 1.089 - 1000.0, rel=1e-6)


async def test_live_close_dust_refused(db):
    class DustInfoStub(StubRest):
        async def exchange_info(self, symbols: list[str]) -> dict:
            return {s: _info(min_qty="50") for s in symbols}

    stub = DustInfoStub(_buy_fill_response(), _sell_fill_response())
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    with pytest.raises(LiveOrderError, match="Dust"):
        await engine.close_position(db, position, market_price=110.0)
    assert position.status == "open"  # untouched


async def test_parse_market_fill_estimates_without_fills():
    response = {"executedQty": "2.0", "cummulativeQuoteQty": "200.0", "status": "FILLED"}
    executed, quote, fee, fee_asset, status = parse_market_fill(response)
    assert executed == 2.0
    assert quote == 200.0
    assert fee == 0.0
    assert fee_asset == ""
    assert status == "FILLED"
