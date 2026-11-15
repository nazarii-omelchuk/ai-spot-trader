"""Trading Manager: open-position lifecycle (SL / TP / trailing) + recovery."""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Position, utcnow
from app.trading.paper import PaperEngine

logger = logging.getLogger(__name__)


class TradingManager:
    """Manages open positions for one mode (paper in Phase 3-5)."""

    def __init__(self, engine: PaperEngine, mode: str = "paper") -> None:
        self._engine = engine
        self._mode = mode
        self._positions: dict[int, Position] = {}
        self._closed_ids: set[int] = set()

    # --- state ---

    @property
    def positions(self) -> dict[int, Position]:
        return self._positions

    def open_symbols(self) -> set[str]:
        return {p.symbol for p in self._positions.values()}

    async def reload_from_db(self, db: AsyncSession) -> int:
        """Recovery after restart: load every open position into memory."""
        rows = (
            await db.scalars(
                select(Position).where(Position.status == "open", Position.mode == self._mode)
            )
        ).all()
        self._positions = {row.id: row for row in rows}
        logger.info("Recovered %s open position(s) from DB", len(self._positions))
        return len(self._positions)

    def register(self, position: Position) -> None:
        self._positions[position.id] = position

    # --- lifecycle ---

    async def on_price_tick(self, db: AsyncSession, symbol: str, price: float) -> Position | None:
        """Check SL/TP/trailing for one symbol; returns a closed position or None."""
        closed: Position | None = None
        for position in list(self._positions.values()):
            if position.symbol != symbol or position.id in self._closed_ids:
                continue
            # 1) Stop loss
            if position.stop_loss is not None and price <= position.stop_loss:
                closed = await self._close(db, position, price, "stop loss")
            # 2) Take profit
            elif position.take_profit is not None and price >= position.take_profit:
                closed = await self._close(db, position, price, "take profit")
            # 3) Trailing stop (activates after +1R)
            else:
                await self._maybe_trail(position, price)
        return closed

    async def _maybe_trail(self, position: Position, price: float) -> None:
        if position.stop_loss is None or position.entry_price <= 0:
            return
        # Frozen initial risk (entry - SL at open); legacy rows without it fall
        # back to the current stop distance.
        risk_distance = position.initial_risk or (position.entry_price - position.stop_loss)
        if risk_distance <= 0:
            return
        if price >= position.entry_price + risk_distance and not position.trailing_active:
            position.trailing_active = True
            logger.info("Trailing activated for %s", position.symbol)
        if position.trailing_active:
            new_stop = price - 2.0 * risk_distance
            if new_stop > position.stop_loss:
                position.stop_loss = round(new_stop, 8)

    async def _close(self, db: AsyncSession, position: Position, price: float, reason: str) -> Position:
        closed = await self._engine.close_position(db, position, price, reason=reason)
        self._closed_ids.add(closed.id)
        self._positions.pop(closed.id, None)
        return closed

    async def close_manual(self, db: AsyncSession, position_id: int, price: float) -> Position | None:
        position = self._positions.get(position_id)
        if position is None:
            return None
        return await self._close(db, position, price, "manual close")

    async def close_all(self, db: AsyncSession, prices: dict[str, float], reason: str) -> list[Position]:
        """Emergency: flatten every open position."""
        closed_list: list[Position] = []
        for position in list(self._positions.values()):
            price = prices.get(position.symbol)
            if price is None:
                logger.warning("No price for %s — position left open", position.symbol)
                continue
            closed_list.append(await self._close(db, position, price, reason))
        return closed_list
