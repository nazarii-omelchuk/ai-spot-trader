"""Paper Trading engine: fee/slippage model, PnL math, exchange filters."""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.exchange.filters import FilterError, SymbolInfo
from app.models import Position, Trade
from app.portfolio.manager import PaperPortfolioState, load_paper_state, save_paper_state
from app.trading.paper import InsufficientFunds, PaperEngine

FEE_BPS = 10.0   # 0.10 %
SLIP_BPS = 5.0   # 0.05 %


@pytest_asyncio.fixture
async def funded_db():
    """DB session with a 10,000 USDT paper balance."""
    from app.database import SessionLocal

    async with SessionLocal() as db:
        await save_paper_state(db, PaperPortfolioState(usdt=10_000.0, initial=10_000.0))
        yield db


@pytest_asyncio.fixture
async def engine():
    return PaperEngine(fee_bps=FEE_BPS, slippage_bps=SLIP_BPS)


def symbol_info(**overrides) -> SymbolInfo:
    defaults = dict(
        symbol="BTCUSDT",
        status="TRADING",
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        step_size=0.00001,
        min_qty=0.00001,
        max_qty=9000.0,
        min_notional=5.0,
    )
    defaults.update(overrides)
    return SymbolInfo(**defaults)


async def test_open_long_math(funded_db, engine):
    position = await engine.open_long(
        funded_db,
        symbol="BTCUSDT",
        quote_amount=1000.0,
        market_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        symbol_info=None,
        reason="test",
    )
    # BUY fills at price*(1+slippage): 100 * 1.0005 = 100.05
    assert position.entry_price == pytest.approx(100.05)
    assert position.quote_spent == 1000.0
    # Fee in base asset: qty * fee_bps -> USDT equivalent = 1000 * 0.001 = 1.0
    assert position.fees_paid == pytest.approx(1.0, abs=1e-6)
    raw_qty = 1000.0 / 100.05
    assert position.quantity == pytest.approx(raw_qty * 0.999)
    assert position.status == "open"
    assert position.stop_loss == 95.0 and position.take_profit == 110.0

    state = await load_paper_state(funded_db)
    assert state.usdt == pytest.approx(9000.0)

    trade = (await funded_db.scalars(select(Trade).where(Trade.side == "BUY"))).one()
    assert trade.symbol == "BTCUSDT"
    assert trade.quantity == pytest.approx(raw_qty)  # gross qty before fee
    assert trade.fee_asset == "BTC"
    assert trade.status == "FILLED"


async def test_close_long_pnl_math(funded_db, engine):
    position = await engine.open_long(
        funded_db,
        symbol="BTCUSDT",
        quote_amount=1000.0,
        market_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        symbol_info=None,
    )
    closed = await engine.close_position(funded_db, position, market_price=110.0, reason="take profit")
    assert closed.status == "closed"
    assert closed.reason_close == "take profit"
    assert closed.closed_at is not None

    # SELL fills at 110*(1-0.0005)=109.945; net proceeds after 0.1% fee.
    net_qty = (1000.0 / 100.05) * 0.999
    proceeds = net_qty * 109.945
    expected_pnl = proceeds * 0.999 - 1000.0
    assert closed.pnl == pytest.approx(expected_pnl, abs=1e-6)
    assert closed.pnl > 0  # sold higher than bought

    state = await load_paper_state(funded_db)
    assert state.usdt == pytest.approx(9000.0 + proceeds * 0.999, abs=1e-6)

    sells = (await funded_db.scalars(select(Trade).where(Trade.side == "SELL"))).all()
    assert len(sells) == 1
    assert sells[0].fee_asset == "USDT"
    assert sells[0].fee == pytest.approx(proceeds * 0.001, abs=1e-6)


async def test_close_at_loss(funded_db, engine):
    position = await engine.open_long(
        funded_db,
        symbol="BTCUSDT",
        quote_amount=1000.0,
        market_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        symbol_info=None,
    )
    closed = await engine.close_position(funded_db, position, market_price=95.0, reason="stop loss")
    assert closed.pnl < 0
    assert closed.pnl == pytest.approx(
        ((1000.0 / 100.05) * 0.999) * 95.0 * 0.9995 * 0.999 - 1000.0, abs=1e-6
    )


async def test_insufficient_funds_rejected(funded_db, engine):
    with pytest.raises(InsufficientFunds):
        await engine.open_long(
            funded_db,
            symbol="BTCUSDT",
            quote_amount=20_000.0,
            market_price=100.0,
            stop_loss=95.0,
            take_profit=110.0,
            symbol_info=None,
        )


async def test_min_notional_filter(funded_db, engine):
    info = symbol_info(min_notional=100.0)
    with pytest.raises(FilterError, match="minNotional"):
        await engine.open_long(
            funded_db,
            symbol="BTCUSDT",
            quote_amount=50.0,
            market_price=100.0,
            stop_loss=95.0,
            take_profit=110.0,
            symbol_info=info,
        )


async def test_quantity_rounded_to_step(funded_db, engine):
    info = symbol_info(step_size=0.5, min_qty=0.5, min_notional=5.0)
    position = await engine.open_long(
        funded_db,
        symbol="BTCUSDT",
        quote_amount=1000.0,
        market_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        symbol_info=info,
    )
    raw_qty = 1000.0 / 100.05  # 9.995 -> floor to step 0.5 -> 9.5
    assert raw_qty % 0.5 != 0
    assert position.quantity == pytest.approx(9.5 * 0.999)
    trade = (await funded_db.scalars(select(Trade).where(Trade.side == "BUY"))).one()
    assert trade.quantity == pytest.approx(9.5)
    assert position.quote_spent == pytest.approx(9.5*100.05)
    assert (await load_paper_state(funded_db)).usdt == pytest.approx(10000-9.5*100.05)


async def test_rejects_non_positive_inputs(funded_db, engine):
    for kwargs in (
        {"market_price": 0.0},
        {"quote_amount": 0.0},
        {"market_price": -5.0},
    ):
        base = dict(
            symbol="BTCUSDT",
            quote_amount=100.0,
            market_price=100.0,
            stop_loss=95.0,
            take_profit=110.0,
            symbol_info=None,
        )
        base.update(kwargs)
        with pytest.raises(ValueError):
            await engine.open_long(funded_db, **base)


async def test_cannot_close_twice(funded_db, engine):
    position = await engine.open_long(
        funded_db,
        symbol="BTCUSDT",
        quote_amount=1000.0,
        market_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        symbol_info=None,
    )
    await engine.close_position(funded_db, position, market_price=105.0)
    assert (await funded_db.scalars(select(Position).where(Position.status == "open"))).all() == []
    with pytest.raises(ValueError, match="not open"):
        await engine.close_position(funded_db, position, market_price=105.0)


async def test_partial_exit_preserves_wallet_and_remaining_basis(funded_db, engine):
    from app.portfolio.manager import get_portfolio_summary
    from app.schemas import BotSettings
    position = await engine.open_long(funded_db, symbol="BTCUSDT", quote_amount=1000,
        market_price=100, stop_loss=95, take_profit=110, symbol_info=None)
    initial_qty = position.quantity
    await engine.close_position(funded_db, position, 110, quantity=initial_qty/2)
    assert position.status == "open"
    assert position.remaining_cost_basis == pytest.approx(500)
    summary = await get_portfolio_summary(funded_db, BotSettings(), {"BTCUSDT": 110})
    assert summary.realized_pnl == pytest.approx(position.realized_pnl)
    assert summary.unrealized_pnl == pytest.approx(initial_qty/2*110-500)
    assert summary.total_value == pytest.approx(10000+summary.realized_pnl+summary.unrealized_pnl)
    await engine.close_position(funded_db, position, 110)
    assert position.status == "closed" and position.remaining_cost_basis == 0
    assert (await load_paper_state(funded_db)).usdt == pytest.approx(10000+position.realized_pnl)


@pytest.mark.parametrize("limits", [{"min_net_rr": 20}, {"max_risk_amount": 1}])
async def test_actual_fill_risk_rejection_never_debits_paper_wallet(funded_db, engine, limits):
    with pytest.raises(ValueError, match="Actual fill"):
        await engine.open_long(funded_db, symbol="BTCUSDT", quote_amount=1000,
            market_price=100, stop_loss=95, take_profit=110, symbol_info=None, **limits)
    assert (await load_paper_state(funded_db)).usdt == 10000
    assert not (await funded_db.scalars(select(Trade))).all()


async def test_concurrent_close_serializes_across_engine_instances(funded_db, engine):
    import asyncio
    from app.database import SessionLocal
    position = await engine.open_long(funded_db, symbol="BTCUSDT", quote_amount=1000,
        market_price=100, stop_loss=95, take_profit=110, symbol_info=None)
    async def close_once():
        async with SessionLocal() as other:
            cached = await other.get(Position, position.id)
            try:
                return await PaperEngine().close_position(other, cached, 110)
            except ValueError as exc:
                return str(exc)
    results = await asyncio.gather(close_once(), close_once())
    assert sum(isinstance(result, Position) for result in results) == 1
    assert len((await funded_db.scalars(select(Trade).where(Trade.side == "SELL"))).all()) == 1
