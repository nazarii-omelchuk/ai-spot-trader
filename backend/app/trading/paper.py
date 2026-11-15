"""Paper Trading engine: realistic order simulation on live Binance prices.

Fees and slippage model (Binance spot):
- BUY: fills at price*(1+slippage); fee is charged in the base asset
  (received quantity is reduced by fee_bps).
- SELL: fills at price*(1-slippage); fee is charged in USDT.
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.exchange.filters import FilterError, SymbolInfo, validate_and_round_quantity
from app.models import Position, Trade, utcnow
from app.portfolio.manager import load_paper_state, save_paper_state

logger = logging.getLogger(__name__)


class InsufficientFunds(Exception):
    pass


class PaperEngine:
    def __init__(self, fee_bps: float = 10.0, slippage_bps: float = 5.0) -> None:
        self._fee_bps = fee_bps
        self._slippage_bps = slippage_bps

    @property
    def buy_fill_price(self) -> float:
        return 1.0 + self._slippage_bps / 10_000.0

    @property
    def sell_fill_price(self) -> float:
        return 1.0 - self._slippage_bps / 10_000.0

    async def open_long(
        self,
        db: AsyncSession,
        *,
        symbol: str,
        quote_amount: float,
        market_price: float,
        stop_loss: float,
        take_profit: float,
        symbol_info: SymbolInfo | None,
        signal_id: int | None = None,
        reason: str = "",
        mode: str = "paper",
    ) -> Position:
        if market_price <= 0:
            raise ValueError("Market price must be positive")
        if quote_amount <= 0:
            raise ValueError("Quote amount must be positive")

        state = await load_paper_state(db)
        if quote_amount > state.usdt + 1e-12:
            raise InsufficientFunds(
                f"Need {quote_amount:.2f} USDT, balance {state.usdt:.2f}"
            )

        fill_price = market_price * self.buy_fill_price
        if symbol_info is not None:
            raw_quantity = quote_amount / fill_price
            quantity = validate_and_round_quantity(symbol_info, raw_quantity)
            notional = quantity * fill_price
            if notional < symbol_info.min_notional:
                raise FilterError(
                    f"Notional {notional:.2f} < minNotional {symbol_info.min_notional}"
                )
        else:
            quantity = quote_amount / fill_price

        fee_qty = quantity * (self._fee_bps / 10_000.0)
        net_quantity = quantity - fee_qty
        if net_quantity <= 0:
            raise FilterError("Fee consumes the whole quantity")

        state.usdt = round(state.usdt - quote_amount, 8)
        await save_paper_state(db, state)

        position = Position(
            symbol=symbol,
            mode=mode,
            status="open",
            quantity=net_quantity,
            entry_price=round(fill_price, 8),
            quote_spent=round(quote_amount, 8),
            fees_paid=round(fee_qty * fill_price, 8),  # fee expressed in USDT equivalent
            stop_loss=stop_loss,
            take_profit=take_profit,
            initial_risk=(
                round(round(fill_price, 8) - stop_loss, 8) if stop_loss is not None else None
            ),
            reason_open=reason or "manual",
        )
        db.add(position)
        await db.flush()

        db.add(
            Trade(
                position_id=position.id,
                signal_id=signal_id,
                symbol=symbol,
                side="BUY",
                order_type="MARKET",
                quantity=quantity,
                price=round(fill_price, 8),
                quote_quantity=round(quote_amount, 8),
                fee=round(fee_qty, 8),
                fee_asset=symbol_info.base_asset if symbol_info else symbol[: -len("USDT")],
                mode=mode,
                status="FILLED",
                reason=reason or "open long",
            )
        )
        await db.commit()
        logger.info("PAPER BUY %s qty=%s fill=%s", symbol, net_quantity, fill_price)
        return position

    async def close_position(
        self,
        db: AsyncSession,
        position: Position,
        market_price: float,
        reason: str = "manual close",
    ) -> Position:
        if position.status != "open":
            raise ValueError("Position is not open")
        # The caller may hold a position loaded in a previous session (detached);
        # re-attach it so mutations are actually persisted on commit.
        if inspect(position).detached:
            position = await db.merge(position)
        fill_price = market_price * self.sell_fill_price
        proceeds = position.quantity * fill_price
        fee = proceeds * (self._fee_bps / 10_000.0)
        net_proceeds = proceeds - fee
        pnl = net_proceeds - position.quote_spent

        position.status = "closed"
        position.closed_at = utcnow()
        position.pnl = round(pnl, 8)
        position.reason_close = reason
        position.updated_at = utcnow()

        state = await load_paper_state(db)
        state.usdt = round(state.usdt + net_proceeds, 8)
        await save_paper_state(db, state)

        db.add(
            Trade(
                position_id=position.id,
                symbol=position.symbol,
                side="SELL",
                order_type="MARKET",
                quantity=position.quantity,
                price=round(fill_price, 8),
                quote_quantity=round(net_proceeds, 8),
                fee=round(fee, 8),
                fee_asset="USDT",
                mode=position.mode,
                status="FILLED",
                reason=reason,
            )
        )
        await db.commit()
        logger.info(
            "PAPER SELL %s fill=%s pnl=%.4f (%s)", position.symbol, fill_price, pnl, reason
        )
        return position
