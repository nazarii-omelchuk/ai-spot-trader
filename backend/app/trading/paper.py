"""Paper execution: actual rounded notional, atomic wallet updates, partial exits."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.exchange.filters import FilterError, SymbolInfo, validate_and_round_quantity
from app.models import Position, Trade
from app.portfolio.manager import load_paper_state, save_paper_state
from app.trading.accounting import apply_exit, entry_violation, execution_lock, initial_strategy_state


class InsufficientFunds(Exception):
    pass


class PaperEngine:
    def __init__(self, fee_bps: float = 10.0, slippage_bps: float = 5.0) -> None:
        self._fee_bps = fee_bps
        self._slippage_bps = slippage_bps

    @property
    def buy_fill_price(self) -> float:
        return 1 + self._slippage_bps / 10000

    @property
    def sell_fill_price(self) -> float:
        return 1 - self._slippage_bps / 10000

    async def open_long(self, db: AsyncSession, *, symbol: str, quote_amount: float,
                        market_price: float, stop_loss: float, take_profit: float,
                        symbol_info: SymbolInfo | None, signal_id: int | None = None,
                        reason: str = "", mode: str = "paper", strategy_state: dict | None = None,
                        min_net_rr: float | None = None, max_risk_amount: float | None = None) -> Position:
        if mode != "paper":
            raise ValueError("Paper engine cannot execute a live position")
        if market_price <= 0 or quote_amount <= 0:
            raise ValueError("Market price and quote amount must be positive")
        async with execution_lock("paper"):
            state = await load_paper_state(db)
            fill_price = market_price * self.buy_fill_price
            if not 0 < stop_loss < fill_price < take_profit:
                raise ValueError("SL/TP must bracket the actual fill")
            quantity = quote_amount / fill_price
            if symbol_info is not None:
                quantity = validate_and_round_quantity(symbol_info, quantity)
                if quantity * fill_price < symbol_info.min_notional:
                    raise FilterError("Rounded notional below minNotional")
            debit = round(quantity * fill_price, 8)
            if debit > state.usdt + 1e-12:
                raise InsufficientFunds(f"Need {debit:.2f} USDT, balance {state.usdt:.2f}")
            fee_qty = quantity * self._fee_bps / 10000
            net_quantity = quantity - fee_qty
            if net_quantity <= 0:
                raise FilterError("Fee consumes the whole quantity")
            violation = entry_violation(price=fill_price, quantity=net_quantity, cost_basis=debit,
                stop_loss=stop_loss, take_profit=take_profit, fee_bps=self._fee_bps,
                slippage_bps=self._slippage_bps, min_net_rr=min_net_rr, max_risk_amount=max_risk_amount)
            if violation:
                raise ValueError(violation)
            state.usdt = round(state.usdt - debit, 8)
            position = Position(symbol=symbol, mode="paper", status="open", quantity=net_quantity,
                initial_quantity=net_quantity, entry_price=fill_price, quote_spent=debit,
                remaining_cost_basis=debit, realized_pnl=0, fees_paid=fee_qty * fill_price,
                stop_loss=stop_loss, take_profit=take_profit, initial_risk=fill_price-stop_loss,
                strategy_state=initial_strategy_state(strategy_state), reason_open=reason or "manual")
            db.add(position)
            await db.flush()
            base = symbol_info.base_asset if symbol_info else symbol.removesuffix("USDT")
            db.add(Trade(position_id=position.id, signal_id=signal_id, symbol=symbol, side="BUY",
                order_type="MARKET", quantity=quantity, price=fill_price, quote_quantity=debit,
                fee=fee_qty, fee_asset=base, fee_quote=fee_qty*fill_price,
                fee_breakdown={base: fee_qty}, mode="paper", status="FILLED", reason=reason or "open long"))
            await save_paper_state(db, state, commit=False)
            await db.commit()
            return position

    async def close_position(self, db: AsyncSession, position: Position, market_price: float,
                             reason: str = "manual close", *, quantity: float | None = None) -> Position:
        async with execution_lock("paper"):
            position = await db.get(Position, position.id, populate_existing=True)
            if position is None or position.status != "open":
                raise ValueError("Position is not open")
            if position.mode != "paper":
                raise ValueError("Paper engine cannot close a live position")
            if market_price <= 0:
                raise ValueError("Market price must be positive")
            sell_qty = position.quantity if quantity is None else quantity
            fill_price = market_price * self.sell_fill_price
            proceeds = sell_qty * fill_price
            fee = proceeds * self._fee_bps / 10000
            realized = apply_exit(position, sell_qty, proceeds-fee, reason)
            position.fees_paid += fee
            state = await load_paper_state(db)
            state.usdt = round(state.usdt + proceeds-fee, 8)
            db.add(Trade(position_id=position.id, symbol=position.symbol, side="SELL", order_type="MARKET",
                quantity=sell_qty, price=fill_price, quote_quantity=proceeds, fee=fee, fee_asset="USDT",
                fee_quote=fee, fee_breakdown={"USDT": fee}, realized_pnl=realized,
                mode="paper", status="FILLED", reason=reason))
            await save_paper_state(db, state, commit=False)
            await db.commit()
            return position
