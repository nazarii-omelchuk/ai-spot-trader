"""Live Trading engine: real Binance Spot MARKET orders (PHASE 7).

Same Position/Trade bookkeeping as PaperEngine, but fills come from the
exchange response (executedQty / cummulativeQuoteQty / commissions) - no
simulated slippage. Fees: taken from the real fill commissions; when Binance
reports no commission rows (rare), the configured taker fee is used as an
estimate.

This engine is ONLY constructed when
  * LIVE_TRADING_ENABLED=true in the environment, and
  * the user passed the double confirmation flow (POST /api/bot/mode).

Stop-loss / take-profit are enforced by the bot loop (TradingManager) with
market orders, exactly like paper mode. Exchange-side OCO is a documented
future improvement.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.exchange.client import BinanceRestClient
from app.exchange.filters import (
    FilterError,
    SymbolInfo,
    round_step,
    validate_and_round_quantity,
)
from app.models import Position, Trade, utcnow

logger = logging.getLogger(__name__)


class LiveOrderError(Exception):
    pass


def parse_market_fill(response: dict[str, Any]) -> tuple[float, float, float, str, str]:
    """Extract (executed_qty, quote_spent, fee_in_base_or_quote, fee_asset, status).

    For a BUY the commission asset is normally the base asset; for a SELL it is
    the quote asset (USDT). Mixed cases are folded into the dominant one by
    volume - a documented approximation for dust-fill corner cases.
    """
    executed = float(response.get("executedQty") or 0.0)
    quote = float(response.get("cummulativeQuoteQty") or 0.0)
    fills = response.get("fills") or []
    status = str(response.get("status") or "FILLED")

    by_asset: dict[str, float] = {}
    for fill in fills:
        asset = str(fill.get("commissionAsset") or "")
        try:
            by_asset[asset] = by_asset.get(asset, 0.0) + float(fill.get("commission") or 0.0)
        except (TypeError, ValueError):
            continue

    if by_asset:
        # Dominant asset = the one with the largest commission value; for spot
        # market orders this is unambiguous in practice.
        fee_asset = max(by_asset.items(), key=lambda kv: kv[1])[0]
        fee = by_asset[fee_asset]
    else:
        # No commission rows reported: estimate with the caller's taker fee
        # (the engine knows its fee_bps); asset chosen by side convention.
        fee = 0.0
        fee_asset = ""
    return executed, quote, fee, fee_asset, status


class LiveEngine:
    def __init__(self, rest: BinanceRestClient, fee_bps: float = 10.0) -> None:
        self._rest = rest
        self._fee_bps = fee_bps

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
        mode: str = "live",
    ) -> Position:
        if market_price <= 0:
            raise ValueError("Market price must be positive")
        if quote_amount <= 0:
            raise ValueError("Quote amount must be positive")

        # LOT_SIZE rounding before the order; NOTIONAL check like paper mode.
        if symbol_info is not None:
            raw_quantity = quote_amount / market_price
            quantity = validate_and_round_quantity(symbol_info, raw_quantity)
            notional = quantity * market_price
            if notional < symbol_info.min_notional:
                raise FilterError(
                    f"Notional {notional:.2f} < minNotional {symbol_info.min_notional}"
                )
            if quantity <= 0:
                raise FilterError("Quantity rounds to zero under LOT_SIZE")
        else:
            quantity = quote_amount / market_price

        # Real order. Exceptions (BinanceAPIError / insufficient funds) propagate
        # to the caller - a failed order must NOT create bookkeeping rows.
        response = await self._rest.place_market_order(symbol, "BUY", quantity)
        executed, quote_spent, fee, fee_asset, status = parse_market_fill(response)
        if executed <= 0 or quote_spent <= 0:
            raise LiveOrderError(
                f"Order did not fill: status={status} executed={executed} quote={quote_spent}"
            )
        fill_price = quote_spent / executed

        if not fee_asset:
            # Estimate: base-asset convention for BUY (mirrors paper mode).
            fee = executed * (self._fee_bps / 10_000.0)
            fee_asset = symbol_info.base_asset if symbol_info else symbol[: -len("USDT")]
        base_asset = symbol_info.base_asset if symbol_info else symbol[: -len("USDT")]
        if fee_asset.upper() == base_asset.upper():
            # Fee charged in the base asset: received quantity is reduced.
            net_quantity = executed - fee
            fees_paid_usdt = fee * fill_price
        elif fee_asset.upper() == "USDT":
            # Fee charged in quote: full executed quantity is ours.
            net_quantity = executed
            fees_paid_usdt = fee
        else:
            # Third asset (e.g. BNB discount): full quantity is ours; the
            # USDT-equivalent is not tracked (real fee stays in the Trade row).
            net_quantity = executed
            fees_paid_usdt = 0.0
        if net_quantity <= 0:
            raise LiveOrderError("Fee consumes the whole quantity")

        position = Position(
            symbol=symbol,
            mode=mode,
            status="open",
            quantity=round(net_quantity, 8),
            entry_price=round(fill_price, 8),
            quote_spent=round(quote_spent, 8),
            fees_paid=round(fees_paid_usdt, 8),
            stop_loss=stop_loss,
            take_profit=take_profit,
            initial_risk=round(round(fill_price, 8) - stop_loss, 8) if stop_loss is not None else None,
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
                quantity=executed,
                price=round(fill_price, 8),
                quote_quantity=round(quote_spent, 8),
                fee=round(fee, 8),
                fee_asset=fee_asset,
                mode=mode,
                status=status,
                reason=reason or "open long (live)",
            )
        )
        await db.commit()
        logger.info(
            "LIVE BUY %s executed=%s fill=%s fee=%s%s",
            symbol, executed, fill_price, fee, fee_asset,
        )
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
        if inspect(position).detached:
            position = await db.merge(position)

        # position.quantity = executed - fee, which may violate LOT_SIZE step.
        # Re-round down to the symbol step so the exchange accepts the SELL.
        sell_quantity = position.quantity
        try:
            infos = await self._rest.exchange_info([position.symbol])
            info = infos.get(position.symbol)
        except Exception:  # noqa: BLE001 - filters unavailable → send raw qty
            info = None
        if info is not None:
            sell_quantity = round_step(sell_quantity, info.step_size, "floor")
            if sell_quantity < info.min_qty:
                raise LiveOrderError(
                    f"Dust position {position.symbol}: net quantity {position.quantity} "
                    f"rounds below LOT_SIZE minQty {info.min_qty} - close it manually"
                )

        response = await self._rest.place_market_order(position.symbol, "SELL", sell_quantity)
        executed, quote_proceeds, fee, fee_asset, status = parse_market_fill(response)
        if quote_proceeds <= 0:
            raise LiveOrderError(
                f"SELL did not fill: status={status} executed={executed} quote={quote_proceeds}"
            )
        fill_price = quote_proceeds / executed if executed > 0 else market_price

        if not fee_asset:
            fee = quote_proceeds * (self._fee_bps / 10_000.0)
            fee_asset = "USDT"
        net_proceeds = quote_proceeds - (fee if fee_asset.upper() == "USDT" else 0.0)
        pnl = net_proceeds - position.quote_spent

        position.status = "closed"
        position.closed_at = utcnow()
        position.pnl = round(pnl, 8)
        position.reason_close = reason
        position.updated_at = utcnow()

        db.add(
            Trade(
                position_id=position.id,
                symbol=position.symbol,
                side="SELL",
                order_type="MARKET",
                quantity=executed,
                price=round(fill_price, 8),
                quote_quantity=round(quote_proceeds, 8),
                fee=round(fee, 8),
                fee_asset=fee_asset or "USDT",
                mode=position.mode,
                status=status,
                reason=reason,
            )
        )
        await db.commit()
        logger.info(
            "LIVE SELL %s fill=%s pnl=%.4f (%s)", position.symbol, fill_price, pnl, reason
        )
        return position
