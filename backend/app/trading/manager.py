"""Serialized position lifecycle, immutable initial risk, and native protection."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Position, utcnow
from app.trading.accounting import remaining_basis
from app.trading.lifecycle import advance_stop
from app.trading.paper import PaperEngine

logger = logging.getLogger(__name__)


class TradingManager:
    def __init__(self, engine: PaperEngine, mode: str = "paper") -> None:
        self._engine = engine
        self._mode = mode
        self._positions: dict[int, Position] = {}
        self.execution_lock = asyncio.Lock()

    @property
    def positions(self) -> dict[int, Position]:
        return self._positions

    def open_symbols(self) -> set[str]:
        return {p.symbol for p in self._positions.values()}

    async def reload_from_db(self, db: AsyncSession) -> int:
        rows = (await db.scalars(select(Position).where(Position.status == "open", Position.mode == self._mode)
            .execution_options(populate_existing=True))).all()
        for row in rows:
            if row.initial_risk is None and not row.trailing_active and row.stop_loss is not None and row.entry_price > row.stop_loss:
                row.initial_risk = row.entry_price-row.stop_loss
            elif row.initial_risk is None and row.trailing_active:
                row.execution_error = "Legacy original risk unknown; existing stop retained without further trailing"
        self._positions = {row.id: row for row in rows}
        return len(rows)

    def register(self, position: Position) -> None:
        if position.status == "open":
            self._positions[position.id] = position

    async def reconcile(self, db: AsyncSession) -> None:
        async with self.execution_lock:
            if hasattr(self._engine, "reconcile_pending"):
                await self._engine.reconcile_pending(db)
            await self.reload_from_db(db)
            if hasattr(self._engine, "reconcile_position"):
                for position in list(self._positions.values()):
                    updated = await self._engine.reconcile_position(db, position)
                    self._remember(updated)
            await db.commit()

    def _remember(self, position: Position) -> None:
        if position.status == "open":
            self._positions[position.id] = position
        else:
            self._positions.pop(position.id, None)

    async def on_price_tick(self, db: AsyncSession, symbol: str, price: float) -> Position | None:
        async with self.execution_lock:
            result = None
            for cached in list(self._positions.values()):
                if cached.symbol != symbol:
                    continue
                position = await db.get(Position, cached.id, populate_existing=True)
                if position is None or position.status != "open":
                    self._positions.pop(cached.id, None)
                    continue
                reason = None
                if position.stop_loss is not None and price <= position.stop_loss:
                    reason = "trailing stop" if position.trailing_active else "stop loss"
                elif position.take_profit is not None and price >= position.take_profit:
                    reason = "take profit"
                else:
                    expiry = (position.strategy_state or {}).get("max_hold_until")
                    if expiry and dt.datetime.fromisoformat(expiry.replace("Z", "+00:00")).replace(tzinfo=None) <= utcnow():
                        reason = "holding timeout"
                if reason:
                    result = await self._close(db, position, price, reason)
                else:
                    old_stop = position.stop_loss
                    await self._maybe_trail(position, price)
                    await db.commit()
                    if position.stop_loss != old_stop and hasattr(self._engine, "ensure_protection"):
                        await self._engine.ensure_protection(db, position)
                    self._remember(position)
            return result

    async def _maybe_trail(self, position: Position, price: float) -> None:
        if position.initial_risk is None and not position.trailing_active and position.stop_loss is not None:
            position.initial_risk = max(0.0, position.entry_price-position.stop_loss)
        stop, active, state = advance_stop(entry_price=position.entry_price, stop_loss=position.stop_loss,
            initial_risk=position.initial_risk, price=price, quantity=position.quantity,
            cost_basis=remaining_basis(position), fee_bps=self._engine._fee_bps,
            slippage_bps=getattr(self._engine, "_slippage_bps", 0), strategy_state=position.strategy_state,
            trailing_active=position.trailing_active)
        position.stop_loss, position.trailing_active, position.strategy_state = stop, active, state

    async def _close(self, db: AsyncSession, position: Position, price: float, reason: str) -> Position:
        result = await self._engine.close_position(db, position, price, reason=reason)
        self._remember(result)
        return result

    async def close_manual(self, db: AsyncSession, position_id: int, price: float) -> Position | None:
        async with self.execution_lock:
            position = await db.get(Position, position_id, populate_existing=True)
            if position is None or position.status != "open" or position.mode != self._mode:
                return None
            return await self._close(db, position, price, "manual close")

    async def close_all(self, db: AsyncSession, prices: dict[str, float], reason: str) -> list[Position]:
        async with self.execution_lock:
            await self.reload_from_db(db)
            results = []
            for position_id in list(self._positions):
                position = await db.get(Position, position_id, populate_existing=True)
                if position is None or position.status != "open":
                    self._positions.pop(position_id, None)
                    continue
                price = prices.get(position.symbol)
                if price is None:
                    position.execution_error = "Emergency close awaiting a fresh market price"
                    continue
                try:
                    result = await self._close(db, position, price, reason)
                    if result.status == "closed":
                        results.append(result.id)
                except Exception as exc:
                    # A failed DB flush may invalidate the session. Durable
                    # exchange intents were already committed before submission.
                    await db.rollback()
                    refreshed = await db.get(Position, position_id, populate_existing=True)
                    if refreshed is not None:
                        refreshed.execution_error = str(exc)
                        self._remember(refreshed)
                        await db.commit()
                    logger.exception("Position %s close requires reconciliation", position_id)
            await db.commit()
            # Later failures roll back/expire ORM instances returned by earlier
            # successful closes; reload only after the final transaction.
            if not results:
                return []
            return list((await db.scalars(select(Position).where(Position.id.in_(results))
                .execution_options(populate_existing=True))).all())
