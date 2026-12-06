"""Journaled Binance execution with native OCO protection and fill reconciliation.

Mutation requests are sent once. A timeout is an unknown result, never permission
to retry. Exchange execution and the local database cannot form one transaction;
durable intents bridge that boundary and block further entries until reconciled.
"""
from __future__ import annotations

import uuid
import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exchange.client import BinanceAPIError, BinanceRestClient, ExecutionUnknown
from app.exchange.filters import FilterError, SymbolInfo, round_step, validate_and_round_quantity, validate_notional
from app.models import OrderIntent, Position, Trade, utcnow
from app.trading.accounting import apply_exit, entry_violation, execution_lock, initial_strategy_state, remaining_basis

TERMINAL = {"FILLED", "CANCELED", "EXPIRED", "EXPIRED_IN_MATCH", "REJECTED"}


def _execution_time(response: dict) -> dt.datetime:
    timestamps = [row.get("time") for row in response.get("fills", []) if row.get("time")]
    timestamp = max(timestamps) if timestamps else response.get("transactTime") or response.get("updateTime")
    return dt.datetime.fromtimestamp(float(timestamp)/1000, dt.timezone.utc).replace(tzinfo=None) if timestamp else utcnow()


class LiveOrderError(Exception):
    pass


def parse_market_fill(response: dict[str, Any]) -> tuple[float, float, float, str, str]:
    """Compatibility summary; engines account every commission asset separately."""
    fees: dict[str, float] = {}
    for fill in response.get("fills") or []:
        asset = str(fill.get("commissionAsset", ""))
        fees[asset] = fees.get(asset, 0) + float(fill.get("commission", 0))
    asset = next(iter(fees)) if len(fees) == 1 else ""
    return (float(response.get("executedQty", 0)), float(response.get("cummulativeQuoteQty", 0)),
            fees.get(asset, 0), asset, str(response.get("status", "UNKNOWN")))


class LiveEngine:
    def __init__(self, rest: BinanceRestClient, fee_bps: float = 10.0, slippage_bps: float = 5.0) -> None:
        self._rest = rest
        self._fee_bps = fee_bps
        self._slippage_bps = slippage_bps

    async def has_unresolved(self, db: AsyncSession) -> bool:
        pending = await db.scalar(select(OrderIntent.id).where(OrderIntent.active_key.is_not(None)).limit(1))
        unprotected = await db.scalar(select(Position.id).where(Position.mode == "live", Position.status == "open",
            Position.protection_status.not_in(["active", "dust"])).limit(1))
        return pending is not None or unprotected is not None

    async def _info(self, symbol: str) -> SymbolInfo:
        infos = await self._rest.exchange_info([symbol])
        info = infos.get(symbol)
        if info is None or not info.tradable:
            raise LiveOrderError("Current exchange filters are required for live execution")
        return info

    async def _fill_response(self, response: dict, symbol: str) -> dict:
        response = dict(response)
        executed = float(response.get("executedQty", 0))
        if executed > 0:
            if not response.get("orderId"):
                raise ExecutionUnknown("Filled order missing exchange order ID")
            if not response.get("fills"):
                response["fills"] = await self._rest.order_trades(symbol, str(response["orderId"]))
            fill_qty = sum(float(row.get("qty", 0)) for row in response["fills"])
            if abs(fill_qty-executed) > max(1e-9, executed*1e-8):
                raise ExecutionUnknown("Commission/fill history is incomplete; execution requires reconciliation")
        return response

    async def _fee_value(self, fees: dict[str, float], base: str, fill_price: float,
                         rates: dict[str, float] | None = None) -> float:
        rates = rates if rates is not None else {}
        value = 0.0
        for asset, amount in fees.items():
            if amount == 0:
                continue
            if asset == "USDT":
                rate = 1.0
            elif asset == base:
                rate = fill_price
            else:
                if asset not in rates:
                    rates[asset] = await self._rest.price(f"{asset}USDT")
                rate = rates[asset]
            if rate <= 0:
                raise ExecutionUnknown(f"Cannot value commission asset {asset}")
            value += amount * rate
        return value

    async def _consume(self, db: AsyncSession, intent: OrderIntent, response: dict) -> Position | None:
        response = await self._fill_response(response, intent.symbol)
        executed = float(response.get("executedQty", 0))
        quote = float(response.get("cummulativeQuoteQty", 0))
        status = str(response.get("status", "UNKNOWN"))
        previous = await db.scalar(select(Trade).where(Trade.client_order_id == intent.client_order_id))
        old_qty = previous.quantity if previous else 0.0
        delta = executed-old_qty
        if delta < -1e-9:
            raise ExecutionUnknown("Exchange cumulative quantity moved backwards")
        position = await db.get(Position, intent.position_id) if intent.position_id else None
        if delta > 1e-12:
            if quote <= 0:
                raise ExecutionUnknown("Filled order missing quote value")
            fees: dict[str, float] = {}
            for row in response.get("fills", []):
                asset = str(row["commissionAsset"]).upper()
                fees[asset] = fees.get(asset, 0) + float(row["commission"])
            old_fees = previous.fee_breakdown if previous else {}
            delta_fees = {asset: amount-float(old_fees.get(asset, 0)) for asset, amount in fees.items()}
            base = intent.symbol.removesuffix("USDT")
            delta_quote = quote-(previous.quote_quantity if previous else 0)
            price = delta_quote/delta
            executed_at = _execution_time(response)
            fee_rates: dict[str, float] = {}
            fee_value = await self._fee_value(delta_fees, base, price, fee_rates)
            base_fee = delta_fees.get(base, 0)
            external_fees = fee_value-base_fee*price
            if intent.side == "BUY":
                if position is None:
                    req = intent.request
                    position = Position(symbol=intent.symbol, mode="live", status="open", quantity=0,
                        initial_quantity=0, quote_spent=0, remaining_cost_basis=0, fees_paid=0, realized_pnl=0,
                        stop_loss=req["stop_loss"], take_profit=req["take_profit"],
                        strategy_state=initial_strategy_state(req.get("strategy_state"), executed_at),
                        protection_status="none", reason_open=req.get("reason", "live entry"), opened_at=executed_at)
                    db.add(position)
                    await db.flush()
                    intent.position_id = position.id
                position.quantity += delta-base_fee
                position.initial_quantity = (position.initial_quantity or 0)+delta-base_fee
                position.quote_spent += delta_quote+external_fees
                position.remaining_cost_basis = (position.remaining_cost_basis or 0)+delta_quote+external_fees
                position.entry_price = quote/executed
                position.initial_risk = position.entry_price-position.stop_loss
                realized = None
            else:
                if position is None:
                    raise ExecutionUnknown("SELL intent missing its position")
                unit_basis = remaining_basis(position)/position.quantity
                realized = apply_exit(position, delta+base_fee, delta_quote-external_fees, intent.request.get("reason", "exchange exit"))
                if position.status == "closed":
                    position.closed_at = executed_at
            position.fees_paid += fee_value
            if previous is None:
                previous = Trade(position_id=position.id, signal_id=intent.request.get("signal_id"), symbol=intent.symbol,
                    side=intent.side, mode="live", order_type=response.get("type", "MARKET"),
                    client_order_id=intent.client_order_id, exchange_order_id=str(response["orderId"]),
                    reason=intent.request.get("reason", "exchange exit"), fee_quote=0, realized_pnl=None)
                db.add(previous)
            previous.quantity = executed
            previous.price = quote/executed
            previous.quote_quantity = quote
            previous.fee_quote = (previous.fee_quote or 0)+fee_value
            previous.fee_breakdown = fees
            previous.fee_asset = next(iter(fees)) if len(fees) == 1 else "USDT"
            previous.fee = next(iter(fees.values())) if len(fees) == 1 else previous.fee_quote
            previous.realized_pnl = (previous.realized_pnl or 0)+(realized or 0) if intent.side == "SELL" else None
            if intent.side == "SELL":
                # Preserve each fill's accounting date even when one order is
                # partially filled on multiple days or reconciled after downtime.
                events, skipped = [], old_qty
                for row in response["fills"]:
                    row_qty = float(row["qty"])
                    take = max(0.0, row_qty-skipped)
                    skipped = max(0.0, skipped-row_qty)
                    if take <= 0:
                        continue
                    row_price = float(row.get("price") or (float(row["quoteQty"])/row_qty if row.get("quoteQty") else price))
                    row_fee = float(row["commission"])*take/row_qty
                    asset = str(row["commissionAsset"]).upper()
                    fee_cost = await self._fee_value({asset: row_fee}, base, row_price, fee_rates)
                    consumed = take+(row_fee if asset == base else 0)
                    external = fee_cost-(row_fee*row_price if asset == base else 0)
                    when = _execution_time({"fills": [row], "transactTime": int(executed_at.replace(tzinfo=dt.timezone.utc).timestamp()*1000)})
                    events.append({"at": when.isoformat(), "pnl": take*row_price-external-consumed*unit_basis})
                if events:
                    events[-1]["pnl"] += realized-sum(event["pnl"] for event in events)
                else:
                    events = [{"at": executed_at.isoformat(), "pnl": realized}]
                previous.realized_events = [*(previous.realized_events or []), *events]
            previous.executed_at = executed_at
        if previous is not None:
            previous.status = status
        intent.response = response
        intent.status = "settled" if status in TERMINAL else "unknown"
        if status in TERMINAL:
            intent.active_key = None
        await db.commit()
        return position

    async def _execute(self, db: AsyncSession, intent: OrderIntent, quantity: float) -> Position | None:
        # Commit-before-send is essential: even a process crash leaves a queryable ID.
        db.add(intent)
        await db.commit()
        try:
            response = await self._rest.place_market_order(intent.symbol, intent.side, quantity, intent.client_order_id)
        except BinanceAPIError as exc:
            intent.status = "rejected"
            intent.active_key = None
            intent.error = str(exc)
            await db.commit()
            raise
        except Exception as exc:
            intent.status = "unknown"
            intent.error = str(exc)
            await db.commit()
            try:
                response = await self._rest.query_order(intent.symbol, intent.client_order_id)
            except Exception as query_exc:
                raise ExecutionUnknown("Order result unknown; new execution blocked pending reconciliation") from query_exc
        position = await self._consume(db, intent, response)
        if intent.active_key:
            # A partial MARKET response must be made terminal before another order.
            try:
                await self._rest.cancel_order(intent.symbol, intent.client_order_id)
            except Exception:
                pass
            response = await self._rest.query_order(intent.symbol, intent.client_order_id)
            position = await self._consume(db, intent, response)
            if intent.active_key:
                raise ExecutionUnknown("Order is still active; execution blocked")
        return position

    async def open_long(self, db: AsyncSession, *, symbol: str, quote_amount: float,
                        market_price: float, stop_loss: float, take_profit: float,
                        symbol_info: SymbolInfo | None, signal_id: int | None = None,
                        reason: str = "", mode: str = "live", strategy_state: dict | None = None,
                        min_net_rr: float | None = None, max_risk_amount: float | None = None) -> Position:
        if mode != "live" or market_price <= 0 or quote_amount <= 0:
            raise ValueError("Invalid live entry")
        async with execution_lock("live"):
            if await self.has_unresolved(db):
                raise LiveOrderError("Unresolved order or unprotected position blocks new live entries")
            existing = await db.scalar(select(Position.id).where(Position.mode == "live", Position.symbol == symbol, Position.status == "open"))
            if existing:
                raise LiveOrderError("Live position for this symbol already exists")
            info = await self._info(symbol)
            if not info.oco_allowed or not {"TAKE_PROFIT", "STOP_LOSS"}.issubset(info.order_types):
                raise LiveOrderError("Symbol must support native OCO with market stop/target orders")
            stop_loss = round_step(stop_loss, info.tick_size, "floor")
            take_profit = round_step(take_profit, info.tick_size, "floor")
            # Reserve adverse price movement AND quote-asset commission. The
            # requested quote amount is a total cost budget, not gross notional.
            buffered_price = market_price*(1+self._slippage_bps/10000)*(1+self._fee_bps/10000)
            qty = validate_and_round_quantity(info, quote_amount/buffered_price)
            validate_notional(info, qty, market_price)
            # Preflight also considers the fee-reduced sell quantity at the stop.
            protected_qty = validate_and_round_quantity(info, qty*(1-self._fee_bps/10000))
            validate_notional(info, protected_qty, stop_loss)
            if not 0 < stop_loss < market_price < take_profit:
                raise ValueError("SL/TP must bracket the current market price")
            intent = OrderIntent(client_order_id=f"ast{uuid.uuid4().hex}", active_key=f"live:BUY:{symbol}",
                symbol=symbol, side="BUY", request={"stop_loss": stop_loss, "take_profit": take_profit,
                "signal_id": signal_id, "reason": reason, "strategy_state": strategy_state or {},
                "quote_budget": quote_amount, "min_net_rr": min_net_rr, "max_risk_amount": max_risk_amount,
                "fee_bps": self._fee_bps, "slippage_bps": self._slippage_bps})
            position = await self._execute(db, intent, qty)
            if position is None:
                raise LiveOrderError("Entry order executed no quantity")
            try:
                await self._ensure_protection(db, position)
                if position.status != "open" or position.protection_status != "active":
                    raise LiveOrderError("Entry did not leave a fully protected open position")
            except BinanceAPIError as exc:
                # Rejected protection is known absent; flatten, never pretend protected.
                position.execution_error = f"Protection rejected: {exc}"
                await db.commit()
                await self._market_exit(db, position, market_price, "protection placement failed")
                raise LiveOrderError("Native protection rejected; entry flattened or retained as explicit dust") from exc
            except Exception as exc:
                position.execution_error = f"Protection requires reconciliation: {exc}"
                await db.commit()
                raise
            return position

    async def _validate_entry(self, db: AsyncSession, position: Position) -> None:
        intent = await db.scalar(select(OrderIntent).where(OrderIntent.position_id == position.id,
            OrderIntent.side == "BUY"))
        if intent is None or intent.request.get("entry_validated"):
            return  # Legacy positions have no recoverable entry decision.
        request = intent.request
        violation = request.get("entry_violation") or entry_violation(price=position.entry_price,
            quantity=position.quantity, cost_basis=position.remaining_cost_basis,
            stop_loss=position.stop_loss, take_profit=position.take_profit,
            fee_bps=request.get("fee_bps", self._fee_bps),
            slippage_bps=request.get("slippage_bps", self._slippage_bps),
            min_net_rr=request.get("min_net_rr"), max_risk_amount=request.get("max_risk_amount"))
        if request.get("quote_budget") is not None and position.quote_spent > request["quote_budget"] + 1e-8:
            violation = "Actual fill cost exceeds the approved quote budget"
        if violation:
            intent.request = {**request, "entry_violation": violation}
            position.execution_error = violation
            await db.commit()
            price = await self._rest.price(position.symbol)
            await self._market_exit(db, position, price, violation)
            raise LiveOrderError(f"{violation}; entry flattened or retained for reconciliation")
        intent.request = {**request, "entry_validated": True}
        await db.commit()

    async def _ensure_protection(self, db: AsyncSession, position: Position) -> None:
        if position.status != "open" or position.protection_status == "active":
            return
        await self._validate_entry(db, position)
        if position.protection_client_id:
            await self._reconcile_protection(db, position)
            if position.protection_status in {"active", "unknown"} or position.status != "open":
                return
        info = await self._info(position.symbol)
        qty = round_step(position.quantity, info.step_size, "floor")
        market = await self._rest.price(position.symbol)
        if qty < info.min_qty or qty*market < info.min_notional:
            position.protection_status = "dust"
            position.execution_error = "Residual dust below exchange execution minimum; retained in portfolio"
            await db.commit()
            return
        stop = round_step(position.stop_loss or 0, info.tick_size, "floor")
        target = round_step(position.take_profit or 0, info.tick_size, "floor")
        if not 0 < stop < market < target:
            await self._market_exit(db, position, market, "protection price already crossed")
            raise LiveOrderError("Entry or stop crossed before protection placement; position flattened")
        cid = f"aso{uuid.uuid4().hex[:28]}"
        position.protection_client_id = cid
        position.protection_status = "pending"
        position.protection_orders = [{"clientOrderId": cid+"t"}, {"clientOrderId": cid+"s"}]
        await db.commit()
        try:
            response = await self._rest.place_oco(position.symbol, qty, stop, target, cid)
        except BinanceAPIError:
            position.protection_status = "rejected"
            position.protection_client_id = None
            position.protection_orders = []
            await db.commit()
            raise
        except Exception:
            position.protection_status = "unknown"
            await db.commit()
            await self._reconcile_protection(db, position)
            if position.protection_status != "active":
                raise ExecutionUnknown("Native protection result is unknown")
            return
        position.protection_order_list_id = str(response["orderListId"])
        position.protection_orders = response["orders"]
        position.protection_status = "active" if response.get("listOrderStatus") == "EXECUTING" else "unknown"
        await db.commit()
        await self._reconcile_protection(db, position)
        if position.status == "open" and position.protection_status != "active":
            raise ExecutionUnknown("Native protection is not active")

    async def _reconcile_protection(self, db: AsyncSession, position: Position) -> None:
        cid = position.protection_client_id
        if not cid:
            return
        response = await self._rest.query_order_list(cid)
        orders = response.get("orders") or position.protection_orders
        if len(orders) != 2:
            raise ExecutionUnknown("Protection order list is incomplete")
        terminal = True
        statuses = []
        for child in orders:
            child_id = child["clientOrderId"]
            row = await self._rest.query_order(position.symbol, child_id)
            status = row.get("status")
            statuses.append(status)
            terminal = terminal and status in TERMINAL
            if float(row.get("executedQty", 0)) > 0:
                intent = await db.scalar(select(OrderIntent).where(OrderIntent.client_order_id == child_id))
                if intent is None:
                    intent = OrderIntent(client_order_id=child_id, symbol=position.symbol, side="SELL",
                        position_id=position.id, request={"reason": "native stop loss" if child_id.endswith("s") else "native take profit"})
                    db.add(intent)
                await self._consume(db, intent, row)
        position.protection_order_list_id = str(response["orderListId"])
        position.protection_orders = orders
        if terminal:
            position.protection_status = "none"
            position.protection_client_id = None
            position.protection_order_list_id = None
            position.protection_orders = []
        elif response.get("listOrderStatus") == "EXECUTING" and (
            all(status == "NEW" for status in statuses) or
            ("PARTIALLY_FILLED" in statuses and all(status in TERMINAL | {"NEW", "PARTIALLY_FILLED"} for status in statuses))
        ):
            position.protection_status = "active"
            if not (position.execution_error or "").startswith("Legacy original risk unknown"):
                position.execution_error = None
        else:
            position.protection_status = "unknown"
        await db.commit()
        if position.protection_status == "unknown":
            raise ExecutionUnknown("Native protection status is not confirmed active")

    async def _cancel_protection(self, db: AsyncSession, position: Position) -> None:
        if not position.protection_client_id:
            return
        await self._reconcile_protection(db, position)
        if not position.protection_client_id:
            return
        cid = position.protection_client_id
        try:
            await self._rest.cancel_order_list(position.symbol, cid)
        except Exception:
            # Query both legs even when cancellation times out or a leg just filled.
            pass
        await self._reconcile_protection(db, position)
        if position.protection_client_id:
            raise ExecutionUnknown("Native orders not confirmed canceled; market SELL blocked")

    async def _market_exit(self, db: AsyncSession, position: Position, market_price: float, reason: str,
                           quantity: float | None = None) -> Position:
        if position.status != "open":
            return position
        info = await self._info(position.symbol)
        if quantity is not None and (quantity <= 0 or quantity > position.quantity + 1e-9):
            raise ValueError("Exit quantity must fit the remaining position")
        requested = position.quantity if quantity is None else quantity
        qty = round_step(requested, info.step_size, "floor")
        if qty < info.min_qty or qty*market_price < info.min_notional:
            position.protection_status = "dust"
            position.execution_error = "Residual dust below exchange execution minimum"
            await db.commit()
            return position
        pending = await db.scalar(select(OrderIntent.id).where(OrderIntent.active_key == f"live:SELL:{position.id}"))
        if pending:
            raise ExecutionUnknown("An earlier SELL must be reconciled first")
        intent = OrderIntent(client_order_id=f"ast{uuid.uuid4().hex}", active_key=f"live:SELL:{position.id}",
            position_id=position.id, symbol=position.symbol, side="SELL", request={"reason": reason})
        result = await self._execute(db, intent, qty)
        return result or position

    async def close_position(self, db: AsyncSession, position: Position, market_price: float,
                             reason: str = "manual close", *, quantity: float | None = None) -> Position:
        async with execution_lock("live"):
            position = await db.get(Position, position.id, populate_existing=True)
            if position is None or position.mode != "live":
                raise ValueError("Live engine requires a live position")
            # A timed-out BUY may still add units, and a timed-out SELL may still
            # remove them. Settle either direction before computing residual qty.
            intents = (await db.scalars(select(OrderIntent).where(OrderIntent.position_id == position.id,
                OrderIntent.active_key.is_not(None)))).all()
            for intent in intents:
                await self._recover_intent(db, intent)
            if position.status != "open":
                return position
            if market_price <= 0:
                raise ValueError("Market price must be positive")
            if quantity is not None and (quantity <= 0 or quantity > position.quantity + 1e-9):
                raise ValueError("Exit quantity must fit the remaining position")
            await self._cancel_protection(db, position)
            try:
                position = await self._market_exit(db, position, market_price, reason, quantity)
            except BinanceAPIError:
                # A known rejected SELL leaves owned inventory. Re-arm native
                # protection; ambiguous SELL outcomes must instead be reconciled.
                await self._ensure_protection(db, position)
                raise
            if position.status == "open":
                try:
                    await self._ensure_protection(db, position)
                except BinanceAPIError:
                    await self._market_exit(db, position, market_price, "residual protection rejected")
                    raise
            return position

    async def _recover_intent(self, db: AsyncSession, intent: OrderIntent) -> None:
        response = await self._rest.query_order(intent.symbol, intent.client_order_id)
        await self._consume(db, intent, response)
        if intent.active_key:
            try:
                await self._rest.cancel_order(intent.symbol, intent.client_order_id)
            except Exception:
                pass
            response = await self._rest.query_order(intent.symbol, intent.client_order_id)
            await self._consume(db, intent, response)
        if intent.active_key:
            raise ExecutionUnknown("Order remains non-terminal; new execution blocked")

    async def reconcile_pending(self, db: AsyncSession) -> None:
        async with execution_lock("live"):
            intents = (await db.scalars(select(OrderIntent).where(OrderIntent.active_key.is_not(None)))).all()
            for intent in intents:
                await self._recover_intent(db, intent)

    async def reconcile_position(self, db: AsyncSession, position: Position) -> Position:
        async with execution_lock("live"):
            position = await db.get(Position, position.id, populate_existing=True)
            await self._reconcile_protection(db, position)
            if position.status == "open":
                try:
                    await self._ensure_protection(db, position)
                except BinanceAPIError:
                    price = await self._rest.price(position.symbol)
                    await self._market_exit(db, position, price, "native protection rejected during recovery")
                    raise
            return position

    async def ensure_protection(self, db: AsyncSession, position: Position) -> None:
        """Replace native protection after a persisted trailing-stop change."""
        async with execution_lock("live"):
            await self._cancel_protection(db, position)
            if position.status == "open":
                try:
                    await self._ensure_protection(db, position)
                except BinanceAPIError:
                    price = await self._rest.price(position.symbol)
                    await self._market_exit(db, position, price, "native protection replacement rejected")
                    raise
