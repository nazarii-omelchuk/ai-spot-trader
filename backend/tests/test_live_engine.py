"""PHASE 7: LiveEngine on a stubbed Binance REST - real fill bookkeeping."""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.exchange.client import BinanceAPIError, ExecutionUnknown
from app.exchange.filters import FilterError, SymbolInfo
from app.models import OrderIntent, Position, Setting, Trade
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
        oco_allowed=True, order_types=("MARKET", "TAKE_PROFIT", "STOP_LOSS"),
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
        self.orders = {}
        self.lists = {}
        self.current_price = 101.0
        self.info = _info()

    async def place_market_order(self, symbol: str, side: str, quantity: float, client_order_id=None) -> dict:
        self.calls.append((symbol, side, quantity))
        response = dict(self.buy_response if side == "BUY" else self.sell_response)
        response.update(orderId=len(self.orders)+1, clientOrderId=client_order_id, type="MARKET")
        self.orders[client_order_id] = response
        return response

    async def exchange_info(self, symbols: list[str]) -> dict:
        return {s: self.info for s in symbols}

    async def price(self, symbol):
        return 300.0 if symbol == "BNBUSDT" else self.current_price

    async def query_order(self, symbol, client_order_id):
        return self.orders[client_order_id]

    async def order_trades(self, symbol, order_id):
        return next(row["fills"] for row in self.orders.values() if str(row["orderId"]) == str(order_id))

    async def place_oco(self, symbol, quantity, stop_loss, take_profit, client_order_id):
        children = []
        for suffix in ["t", "s"]:
            cid = client_order_id+suffix
            row = {"orderId": len(self.orders)+1, "clientOrderId": cid, "status": "NEW", "executedQty": "0", "cummulativeQuoteQty": "0", "fills": []}
            self.orders[cid] = row
            children.append({"orderId": row["orderId"], "clientOrderId": cid})
        result = {"orderListId": len(self.lists)+1, "listOrderStatus": "EXECUTING", "orders": children}
        self.lists[client_order_id] = result
        return result

    async def query_order_list(self, client_order_id):
        return self.lists[client_order_id]

    async def cancel_order_list(self, symbol, client_order_id):
        result = self.lists[client_order_id]
        for child in result["orders"]:
            row = self.orders[child["clientOrderId"]]
            if row["status"] == "NEW":
                row["status"] = "CANCELED"
        result["listOrderStatus"] = "ALL_DONE"
        return result


class FailingRest(StubRest):
    async def place_market_order(self, symbol: str, side: str, quantity: float, client_order_id=None) -> dict:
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

    # Total budget reserves adverse slippage and quote-asset commission.
    assert engine._rest.calls == [("TESTUSDT", "BUY", 9.886)]  # noqa: SLF001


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

    assert closed.status == "open"  # residual base-asset dust must not disappear
    assert closed.protection_status == "dust"
    assert closed.quantity == pytest.approx(0.0001)
    assert closed.reason_close == "take profit"
    # SELL quantity re-rounded down to step 0.001: 9.9 - 0.0099 = 9.8901 -> 9.89.
    assert stub.calls[-1] == ("TESTUSDT", "SELL", 9.89)
    # pnl = real proceeds 1089 - USDT fee 1.089 - quote spent 1000.
    assert closed.pnl == pytest.approx(1089.0 - 1.089 - 1000.0*(9.89/9.8901), rel=1e-6)
    assert closed.remaining_cost_basis == pytest.approx(1000.0*(0.0001/9.8901))


async def test_live_close_dust_refused(db):
    stub = StubRest(_buy_fill_response(), _sell_fill_response())
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    stub.info = _info(min_qty="50")
    await engine.close_position(db, position, market_price=110.0)
    assert position.status == "open"
    assert position.protection_status == "dust"
    assert len(stub.calls) == 1


async def test_parse_market_fill_estimates_without_fills():
    response = {"executedQty": "2.0", "cummulativeQuoteQty": "200.0", "status": "FILLED"}
    executed, quote, fee, fee_asset, status = parse_market_fill(response)
    assert executed == 2.0
    assert quote == 200.0
    assert fee == 0.0
    assert fee_asset == ""
    assert status == "FILLED"


async def test_timeout_after_accepted_buy_is_queried_not_resent(db):
    class TimeoutRest(StubRest):
        async def place_market_order(self, symbol, side, quantity, client_order_id=None):
            await super().place_market_order(symbol, side, quantity, client_order_id)
            raise ExecutionUnknown("response lost after matching")
    stub = TimeoutRest(_buy_fill_response())
    position = await _open(db, LiveEngine(stub))
    assert len(stub.calls) == 1
    assert position.protection_status == "active"
    intent = (await db.scalars(select(OrderIntent))).one()
    assert intent.active_key is None and intent.status == "settled"
    trade = (await db.scalars(select(Trade))).one()
    assert trade.client_order_id == intent.client_order_id
    assert trade.exchange_order_id


async def test_unknown_buy_survives_restart_and_blocks_duplicate(db):
    class TimeoutRest(StubRest):
        unavailable = True
        async def place_market_order(self, symbol, side, quantity, client_order_id=None):
            await super().place_market_order(symbol, side, quantity, client_order_id)
            raise ExecutionUnknown("timeout")
        async def query_order(self, symbol, client_order_id):
            if self.unavailable:
                raise ExecutionUnknown("query unavailable")
            return await super().query_order(symbol, client_order_id)
    stub = TimeoutRest(_buy_fill_response())
    with pytest.raises(ExecutionUnknown):
        await _open(db, LiveEngine(stub))
    with pytest.raises(LiveOrderError, match="Unresolved"):
        await _open(db, LiveEngine(stub))
    assert len(stub.calls) == 1
    stub.unavailable = False
    recovered_engine = LiveEngine(stub)
    await recovered_engine.reconcile_pending(db)
    position = (await db.scalars(select(Position))).one()
    await recovered_engine.reconcile_position(db, position)
    assert position.protection_status == "active"
    assert len(stub.calls) == 1


async def test_partial_sell_retains_quantity_and_allocates_only_sold_basis(db):
    response = _sell_fill_response(proceeds="440", qty="4")
    response["fills"][0]["commission"] = "0.44"
    stub = StubRest(_buy_fill_response(), response)
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    original_qty = position.quantity
    await engine.close_position(db, position, 110)
    assert position.status == "open"
    assert position.quantity == pytest.approx(original_qty-4)
    assert position.remaining_cost_basis == pytest.approx(1000*(original_qty-4)/original_qty)
    assert position.realized_pnl == pytest.approx(440-0.44-1000*4/original_qty)
    assert position.protection_status == "active"


async def test_all_commission_assets_are_costed_without_double_base_fee(db):
    buy = _buy_fill_response()
    buy["fills"] = [
        {"qty": "3.3", "commission": "0.0033", "commissionAsset": "TEST"},
        {"qty": "3.3", "commission": "0.33", "commissionAsset": "USDT"},
        {"qty": "3.3", "commission": "0.001", "commissionAsset": "BNB"},
    ]
    position = await _open(db, LiveEngine(StubRest(buy)), quote=1100)
    assert position.quantity == pytest.approx(9.9-0.0033)
    assert position.quote_spent == pytest.approx(1000+0.33+0.3)
    assert position.fees_paid == pytest.approx(0.0033*(1000/9.9)+0.33+0.3)
    trade = (await db.scalars(select(Trade))).one()
    assert set(trade.fee_breakdown) == {"TEST", "USDT", "BNB"}


async def test_native_fill_during_cancel_prevents_duplicate_market_sell(db):
    buy = _buy_fill_response()
    buy["fills"][0]["commission"] = "0"
    class RaceRest(StubRest):
        async def cancel_order_list(self, symbol, client_order_id):
            child = self.lists[client_order_id]["orders"][0]
            response = _sell_fill_response(proceeds="1089", qty="9.9")
            response.update(orderId=child["orderId"], clientOrderId=child["clientOrderId"], type="TAKE_PROFIT")
            self.orders[child["clientOrderId"]] = response
            return await super().cancel_order_list(symbol, client_order_id)
    stub = RaceRest(buy)
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    await engine.close_position(db, position, 110)
    assert position.status == "closed"
    assert len(stub.calls) == 1  # BUY only; native SELL was reconciled.
    sells = (await db.scalars(select(Trade).where(Trade.side == "SELL"))).all()
    assert len(sells) == 1


async def test_uncertain_native_cancel_never_sends_market_sell(db):
    class NoCancelRest(StubRest):
        async def cancel_order_list(self, symbol, client_order_id):
            raise ExecutionUnknown("cancellation status unknown")
    stub = NoCancelRest(_buy_fill_response(), _sell_fill_response())
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    with pytest.raises(ExecutionUnknown, match="market SELL blocked"):
        await engine.close_position(db, position, 110)
    assert len(stub.calls) == 1
    assert position.protection_status == "active"


async def test_rejected_oco_flattens_filled_entry(db):
    class RejectOcoRest(StubRest):
        async def place_oco(self, *args):
            raise BinanceAPIError(400, -2010, "OCO rejected")
    stub = RejectOcoRest(_buy_fill_response(), _sell_fill_response())
    with pytest.raises(LiveOrderError, match="protection rejected"):
        await _open(db, LiveEngine(stub))
    assert [side for _, side, _ in stub.calls] == ["BUY", "SELL"]
    position = (await db.scalars(select(Position))).one()
    assert position.quantity == pytest.approx(0.0001)


async def test_no_native_capability_refuses_buy_before_submission(db):
    from dataclasses import replace
    stub = StubRest(_buy_fill_response())
    stub.info = replace(stub.info, oco_allowed=False)
    with pytest.raises(LiveOrderError, match="native OCO"):
        await _open(db, LiveEngine(stub))
    assert stub.calls == []


@pytest.mark.parametrize("limits", [{"min_net_rr": 20}, {"max_risk_amount": 1}])
async def test_actual_fill_risk_violation_flattens_instead_of_protecting_invalid_entry(db, limits):
    stub = StubRest(_buy_fill_response(), _sell_fill_response())
    with pytest.raises(LiveOrderError, match="Actual fill"):
        await LiveEngine(stub).open_long(db, symbol="TESTUSDT", quote_amount=1000,
            market_price=101, stop_loss=95, take_profit=115, symbol_info=None, **limits)
    assert [side for _, side, _ in stub.calls] == ["BUY", "SELL"]
    assert not stub.lists
    intent = await db.scalar(select(OrderIntent).where(OrderIntent.side == "BUY"))
    assert intent.request["entry_violation"]
    assert intent.request[next(iter(limits))] == next(iter(limits.values()))


async def test_fill_beyond_target_is_flattened_even_if_last_quote_is_still_inside_bracket(db):
    buy = _buy_fill_response()
    buy["cummulativeQuoteQty"] = "1200"
    stub = StubRest(buy, _sell_fill_response())
    with pytest.raises(LiveOrderError, match="actual fill"):
        await _open(db, LiveEngine(stub), quote=1300)
    assert [side for _, side, _ in stub.calls] == ["BUY", "SELL"]
    assert not stub.lists


async def test_total_fill_cost_above_budget_is_flattened(db):
    buy = _buy_fill_response()
    buy["fills"][0].update(commission="1", commissionAsset="USDT")
    stub = StubRest(buy, _sell_fill_response(qty="9.9"))
    with pytest.raises(LiveOrderError, match="quote budget"):
        await _open(db, LiveEngine(stub))
    assert [side for _, side, _ in stub.calls] == ["BUY", "SELL"]


async def test_native_protection_timeout_queries_list_without_duplicate_oco(db):
    class TimeoutOcoRest(StubRest):
        async def place_oco(self, *args):
            await super().place_oco(*args)
            raise ExecutionUnknown("lost OCO response")
    stub = TimeoutOcoRest(_buy_fill_response())
    position = await _open(db, LiveEngine(stub))
    assert position.protection_status == "active"
    assert len(stub.lists) == 1 and len(stub.calls) == 1


async def test_manual_close_blocks_while_partial_buy_is_nonterminal(db):
    buy = _buy_fill_response()
    buy["status"] = "PARTIALLY_FILLED"
    class PartialBuyRest(StubRest):
        cancelable = False
        async def cancel_order(self, symbol, client_order_id):
            if self.cancelable:
                self.orders[client_order_id]["status"] = "CANCELED"
            else:
                raise ExecutionUnknown("BUY still active")
    stub = PartialBuyRest(buy, _sell_fill_response())
    engine = LiveEngine(stub)
    with pytest.raises(ExecutionUnknown, match="still active"):
        await _open(db, engine)
    position = (await db.scalars(select(Position))).one()
    with pytest.raises(ExecutionUnknown, match="non-terminal"):
        await engine.close_position(db, position, 110)
    assert len(stub.calls) == 1
    stub.cancelable = True
    await engine.reconcile_pending(db)
    await engine.reconcile_position(db, position)
    assert position.protection_status == "active"


async def test_concurrent_live_close_across_instances_sends_only_one_sell(db):
    import asyncio
    from app.database import SessionLocal
    buy = _buy_fill_response()
    buy["fills"][0]["commission"] = "0"
    stub = StubRest(buy, _sell_fill_response(qty="9.9"))
    position = await _open(db, LiveEngine(stub))
    async def close_once():
        async with SessionLocal() as other:
            cached = await other.get(Position, position.id)
            return await LiveEngine(stub).close_position(other, cached, 110)
    results = await asyncio.gather(close_once(), close_once())
    assert all(position.status == "closed" for position in results)
    assert [side for _, side, _ in stub.calls] == ["BUY", "SELL"]


async def test_recovered_previous_day_fill_uses_exchange_time_and_daily_pnl(db):
    import datetime as dt
    from app.models import utcnow
    from app.portfolio.manager import get_portfolio_summary
    from app.schemas import BotSettings
    yesterday = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)-dt.timedelta(hours=1)
    stamp = int(yesterday.replace(tzinfo=dt.timezone.utc).timestamp()*1000)
    sell = _sell_fill_response()
    sell["transactTime"] = stamp
    stub = StubRest(_buy_fill_response(), sell)
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    await engine.close_position(db, position, 110)
    trade = await db.scalar(select(Trade).where(Trade.side == "SELL"))
    assert trade.executed_at == yesterday
    summary = await get_portfolio_summary(db, BotSettings(), {"TESTUSDT": 110}, mode="live", usdt_balance=1000)
    assert summary.realized_pnl > 0
    assert summary.realized_pnl_today == 0
    assert summary.pnl_7d == summary.realized_pnl


async def test_partial_fills_across_days_keep_separate_realized_dates(db):
    import datetime as dt
    from app.models import utcnow
    from app.portfolio.manager import get_portfolio_summary
    from app.schemas import BotSettings
    now = utcnow()-dt.timedelta(seconds=1)
    yesterday = now.replace(hour=0, minute=0, second=0, microsecond=0)-dt.timedelta(hours=1)
    sell = _sell_fill_response(proceeds="880", qty="8")
    sell["fills"] = [{"qty": "4", "price": "110", "commission": ".44", "commissionAsset": "USDT",
        "time": int(when.replace(tzinfo=dt.timezone.utc).timestamp()*1000)} for when in (yesterday, now)]
    stub = StubRest(_buy_fill_response(), sell)
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    await engine.close_position(db, position, 110)
    trade = await db.scalar(select(Trade).where(Trade.side == "SELL"))
    summary = await get_portfolio_summary(db, BotSettings(), {"TESTUSDT": 110}, mode="live", usdt_balance=1000)
    assert len(trade.realized_events) == 2
    assert summary.realized_pnl_today == pytest.approx(trade.realized_pnl/2)


async def test_unknown_native_leg_status_is_not_reported_as_protected(db):
    stub = StubRest(_buy_fill_response())
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    stub.orders[position.protection_orders[0]["clientOrderId"]]["status"] = "UNKNOWN"
    with pytest.raises(ExecutionUnknown, match="not confirmed"):
        await engine.reconcile_position(db, position)
    assert position.protection_status == "unknown"


async def test_invalid_partial_quantity_keeps_existing_native_protection(db):
    stub = StubRest(_buy_fill_response())
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    original = position.protection_client_id
    with pytest.raises(ValueError, match="remaining"):
        await engine.close_position(db, position, 110, quantity=position.quantity+1)
    assert position.protection_client_id == original and position.protection_status == "active"
    assert all(stub.orders[child["clientOrderId"]]["status"] == "NEW" for child in position.protection_orders)


async def test_known_rejected_manual_sell_restores_native_protection(db):
    class RejectSellRest(StubRest):
        async def place_market_order(self, symbol, side, quantity, client_order_id=None):
            if side == "SELL":
                raise BinanceAPIError(400, -2010, "SELL rejected")
            return await super().place_market_order(symbol, side, quantity, client_order_id)
    stub = RejectSellRest(_buy_fill_response())
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    original = position.protection_client_id
    with pytest.raises(BinanceAPIError):
        await engine.close_position(db, position, 110)
    assert position.protection_status == "active" and position.protection_client_id != original


async def test_reconciliation_hydrates_missing_commissions_before_accounting(db):
    class MissingFillsRest(StubRest):
        async def place_market_order(self, *args, **kwargs):
            response = await super().place_market_order(*args, **kwargs)
            return {key: value for key, value in response.items() if key != "fills"}
    stub = MissingFillsRest(_buy_fill_response())
    position = await _open(db, LiveEngine(stub))
    assert position.quantity == pytest.approx(9.8901)
    assert position.fees_paid == pytest.approx(1)


async def test_successful_protection_reconciliation_clears_stale_execution_error(db):
    stub = StubRest(_buy_fill_response())
    engine = LiveEngine(stub)
    position = await _open(db, engine)
    position.execution_error = "Protection requires reconciliation: network unavailable"
    await db.commit()
    await engine.reconcile_position(db, position)
    assert position.execution_error is None and position.protection_status == "active"
