"""Bot Runner: the 24/7 trading loop with risk-gated execution.

States: stopped -> starting -> running -> stopping -> stopped.
Emergency stop flattens positions and blocks new trades until explicitly cleared.

The runner never trusts cached settings: every cycle re-reads BotSettings and
BotState from the DB. Unhandled cycle errors are logged to ErrorLog and the
loop keeps running (no unbounded auto-spend, no silent death).
"""
from __future__ import annotations

import asyncio
import logging
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exchange.filters import FilterError, SymbolInfo
from app.market.data import MarketDataService
from app.models import BotState, ErrorLog, Position, SignalRecord, utcnow
from app.portfolio.manager import (
    get_portfolio_summary,
    write_equity_snapshot,
)
from app.risk.manager import RiskManager
from app.schemas import BotSettings
from app.services.settings import get_bot_settings
from app.strategy.engine import StrategyEngine
from app.trading.live import LiveEngine, LiveOrderError
from app.trading.manager import TradingManager
from app.trading.paper import InsufficientFunds, PaperEngine

logger = logging.getLogger(__name__)

SNAPSHOT_INTERVAL_SEC = 300
WATCHLIST_REFRESH_SEC = 900
CYCLE_INTERVAL_SEC = 30
SYMBOLS_PER_CYCLE = 20
_MIN_SCORE_TO_RECORD = 50.0

from app.market.universe import STABLE_BASES as _STABLE_BASES


class BotRunner:
    def __init__(self, market_data: MarketDataService) -> None:
        self._market = market_data
        self._settings = BotSettings()
        self._strategy = StrategyEngine(market_data, self._settings)
        self._risk = RiskManager(self._settings)
        self._engine = self._build_engine(self._settings)
        self._trading = TradingManager(self._engine, mode="paper")

        self._task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()
        self._emergency_event = asyncio.Event()
        self._last_snapshot = 0.0
        self._last_watchlist_refresh = 0.0
        self._watchlist: list[str] = []
        self._watch_cursor = 0

    # ------------------------------------------------------------------ #
    # Public control API
    # ------------------------------------------------------------------ #

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def trading_manager(self) -> TradingManager:
        return self._trading

    def _build_engine(self, settings: BotSettings):
        """Trading engine per mode: paper simulation or real Binance orders.

        LiveEngine is only constructed when the environment explicitly enables
        it (LIVE_TRADING_ENABLED=true) AND API keys are configured; the API and
        start() double-check this before any live order can be sent. A live
        setting without the environment flag raises loudly - it must never
        silently degrade to simulated fills.
        """
        from app.config import settings as app_config

        if settings.mode == "live":
            if not app_config.live_trading_enabled or not app_config.binance_configured:
                raise RuntimeError(
                    "Bot settings request LIVE mode, but it is not enabled "
                    "(LIVE_TRADING_ENABLED=false) or Binance API keys are missing. "
                    "Switch back to paper or fix the environment."
                )
            return LiveEngine(rest=self._market.rest, fee_bps=settings.fees.taker_bps)
        return PaperEngine(fee_bps=settings.fees.taker_bps, slippage_bps=5.0)

    async def start(self) -> tuple[bool, str]:
        if self._emergency_event.is_set():
            return False, "Emergency stop is active - clear it first"
        if self.is_running:
            return False, "Bot is already running"

        async with self._session() as db:
            state = await self._get_state(db)
            settings = await get_bot_settings(db)
            # Defense in depth: the API endpoint already refuses live starts
            # without the env flag / keys; the runner refuses again.
            if settings.mode == "live":
                from app.config import settings as app_config

                if not app_config.live_trading_enabled:
                    return False, "Live trading is disabled (LIVE_TRADING_ENABLED=false)"
                if not app_config.binance_configured:
                    return False, "Live mode requires Binance API keys"
            self._apply_settings(settings)
            state.mode = settings.mode
            state.status = "running"
            state.started_at = utcnow()
            state.stopped_at = None
            state.last_error = None
            state.last_error_at = None
            await db.commit()
            await self._trading.reload_from_db(db)

        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="bot-runner")
        logger.info("Bot started (mode=%s)", settings.mode)
        return True, "Bot started"

    async def stop(self) -> tuple[bool, str]:
        if not self.is_running:
            await self._set_status("stopped")
            return False, "Bot is not running"
        self._stop_event.set()
        await self._set_status("stopping")
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=10)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._task.cancel()
        self._task = None
        await self._set_status("stopped")
        logger.info("Bot stopped")
        return True, "Bot stopped"

    async def emergency_stop(self) -> tuple[bool, str]:
        """Flatten all open positions and halt trading until cleared."""
        self._emergency_event.set()
        # One session for reload + close + state: keeps ORM objects attached
        # and covers the case where the bot was stopped or the process restarted.
        async with self._session() as db:
            await self._trading.reload_from_db(db)
            prices = {
                s: await self._safe_price(s) for s in self._trading.open_symbols()
            }
            closed = await self._trading.close_all(db, prices, "EMERGENCY STOP")
            state = await self._get_state(db)
            state.status = "emergency_stopped"
            state.emergency_stop = True
            state.last_error = "Emergency stop triggered by user"
            state.last_error_at = utcnow()
            await db.commit()
        if self.is_running:
            self._stop_event.set()
            if self._task is not None:
                try:
                    await asyncio.wait_for(self._task, timeout=5)
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    self._task.cancel()
            self._task = None
        logger.warning("EMERGENCY STOP: closed %s position(s)", len(closed))
        return True, f"Emergency stop: closed {len(closed)} position(s)"

    async def clear_emergency(self) -> tuple[bool, str]:
        if not self._emergency_event.is_set() and not await self._db_emergency_flag():
            return False, "Emergency stop is not active"
        self._emergency_event.clear()
        async with self._session() as db:
            state = await self._get_state(db)
            state.emergency_stop = False
            state.status = "stopped"
            state.last_error = None
            await db.commit()
        logger.info("Emergency stop cleared")
        return True, "Emergency stop cleared"

    async def _db_emergency_flag(self) -> bool:
        async with self._session() as db:
            state = await self._get_state(db)
            return bool(state.emergency_stop)

    async def apply_settings(self, settings: BotSettings) -> None:
        self._apply_settings(settings)

    # ------------------------------------------------------------------ #
    # Main loop
    # ------------------------------------------------------------------ #

    async def _loop(self) -> None:
        consecutive_errors = 0
        while not self._stop_event.is_set():
            started = time.monotonic()
            try:
                await self._cycle()
                consecutive_errors = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — the loop must survive anything
                consecutive_errors += 1
                logger.exception("Bot cycle failed (%s consecutive)", consecutive_errors)
                await self._record_error(f"Cycle error: {exc.__class__.__name__}: {exc}")
            elapsed = time.monotonic() - started
            sleep_for = max(1.0, CYCLE_INTERVAL_SEC - elapsed)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_for)
            except asyncio.TimeoutError:
                pass

    async def _cycle(self) -> None:
        async with self._session() as db:
            settings = await get_bot_settings(db)
            self._apply_settings(settings)
            state = await self._get_state(db)
            # Refresh the in-memory open positions so every mutation in this
            # cycle (SL/TP/trailing) happens on objects attached to THIS
            # session and is persisted by the commit below.
            await self._trading.reload_from_db(db)

            # 1) Update open positions (SL/TP/trailing) with fresh prices.
            for symbol in list(self._trading.open_symbols()):
                price = await self._safe_price(symbol)
                if price is None:
                    continue
                await self._trading.on_price_tick(db, symbol, price)
            state.last_sync_at = utcnow()

            # 2) Refresh watchlist periodically.
            now = time.monotonic()
            if now - self._last_watchlist_refresh > WATCHLIST_REFRESH_SEC:
                await self._refresh_watchlist(db, settings)
                self._last_watchlist_refresh = now

            # 3) Analyze a rotating window of the watchlist.
            await self._scan_and_trade(db, settings, state)

            # 4) Periodic equity snapshot.
            if now - self._last_snapshot > SNAPSHOT_INTERVAL_SEC:
                summary = await self._summary(db, settings)
                await write_equity_snapshot(db, summary)
                self._last_snapshot = now

            await db.commit()

    async def _scan_and_trade(self, db: AsyncSession, settings: BotSettings, state: BotState) -> None:
        if not self._watchlist:
            return
        window = self._next_watch_window()
        summary = await self._summary(db, settings)
        state_row = state

        for symbol in window:
            if symbol in self._trading.open_symbols():
                continue
            signal = await self._strategy.analyze_symbol(symbol)
            if signal is None:
                continue
            accepted = False
            if signal.direction == "LONG" and signal.score >= settings.strategy.min_signal_score:
                # The strategy engine applies the score gate too; the runner
                # re-checks so no path can execute below-threshold signals.
                info = self._market.symbol_infos.get(symbol)
                decision = self._risk.check_entry(
                    balance_usdt=summary.usdt_balance,
                    open_positions=summary.open_positions,
                    open_symbols=self._trading.open_symbols(),
                    equity_peak=0.0,  # refined by _drawdown_gate below
                    equity_now=summary.total_value,
                    realized_pnl_today=summary.realized_pnl_today,
                    symbol=symbol,
                    entry_price=signal.entry_price,
                    stop_loss=signal.stop_loss or 0.0,
                    take_profit=signal.take_profit or 0.0,
                    symbol_info=info,
                    emergency_stop=self._emergency_event.is_set() or bool(state.emergency_stop),
                    bot_running=True,
                )
                # Real equity peak for the drawdown gate.
                if decision.allowed:
                    decision = await self._drawdown_gate(db, settings, summary, decision)
                if decision.allowed:
                    accepted = await self._open_position(db, settings, signal, decision, info)
                elif decision.reason:
                    signal.reasons.append(f"risk: {decision.reason}")
            if signal.score >= _MIN_SCORE_TO_RECORD or accepted:
                await self._record_signal(db, settings, signal, accepted)

    async def _open_position(self, db: AsyncSession, settings: BotSettings, signal, decision, info) -> bool:
        try:
            price = await self._safe_price(signal.symbol)
        except Exception:  # noqa: BLE001
            price = None
        if price is None:
            return False
        try:
            signal_id = await self._persist_signal(db, settings, signal, accepted=True)
            position = await self._engine.open_long(
                db,
                symbol=signal.symbol,
                quote_amount=decision.position_quote,
                market_price=price,
                stop_loss=decision.stop_loss or signal.stop_loss,
                take_profit=decision.take_profit or signal.take_profit,
                symbol_info=info,
                signal_id=signal_id,
                reason=f"signal {signal.score:.0f}: {signal.reason_text[:180]}",
                mode=settings.mode,
            )
        except InsufficientFunds as exc:
            logger.warning("Open %s rejected: %s", signal.symbol, exc)
            return False
        except (ValueError, FilterError, LiveOrderError) as exc:
            logger.warning("Open %s rejected: %s", signal.symbol, exc)
            return False
        except Exception:  # noqa: BLE001
            logger.exception("Open %s failed", signal.symbol)
            return False
        self._trading.register(position)
        logger.info(
            "OPEN %s quote=%.2f @%.8g SL=%.8g TP=%.8g",
            signal.symbol, decision.position_quote, position.entry_price,
            position.stop_loss or 0, position.take_profit or 0,
        )
        return True

    async def _drawdown_gate(self, db: AsyncSession, settings: BotSettings, summary, decision):
        from sqlalchemy import func

        from app.models import EquitySnapshot

        peak = await db.scalar(
            select(func.max(EquitySnapshot.total_value)).where(EquitySnapshot.mode == settings.mode)
        )
        peak = peak if peak is not None else summary.total_value
        floor = peak * (1 - settings.risk.max_drawdown_pct / 100.0)
        if summary.total_value < floor:
            from app.risk.manager import RiskDecision

            return RiskDecision(
                False,
                f"Max drawdown {settings.risk.max_drawdown_pct}% breached "
                f"(equity {summary.total_value:.2f} vs peak {peak:.2f})",
            )
        return decision

    async def _refresh_watchlist(self, db: AsyncSession, settings: BotSettings) -> None:
        try:
            tickers = await self._market.rest.ticker_24h()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Watchlist refresh failed: %s", exc)
            return
        usdt = [
            t
            for t in tickers
            if t.symbol.endswith("USDT")
            and t.symbol[:-4] not in _STABLE_BASES
            and t.quote_volume >= settings.scanner.min_quote_volume_24h
        ]
        usdt.sort(key=lambda t: t.quote_volume, reverse=True)
        self._watchlist = [t.symbol for t in usdt[: settings.scanner.max_watchlist]]
        self._watch_cursor = 0
        # Ensure we have filters for the symbols we may trade.
        top = self._watchlist[:SYMBOLS_PER_CYCLE]
        try:
            await self._market.ensure_symbol_infos(top)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Symbol infos refresh failed: %s", exc)
        logger.info("Watchlist refreshed: %s symbols", len(self._watchlist))

    def _next_watch_window(self) -> list[str]:
        if not self._watchlist:
            return []
        window = []
        n = len(self._watchlist)
        for _ in range(SYMBOLS_PER_CYCLE):
            symbol = self._watchlist[self._watch_cursor % n]
            self._watch_cursor = (self._watch_cursor + 1) % n
            window.append(symbol)
        return list(dict.fromkeys(window))

    async def _price_map(self) -> dict[str, float]:
        prices: dict[str, float] = {}
        for symbol in self._trading.open_symbols():
            price = await self._safe_price(symbol)
            if price is not None:
                prices[symbol] = price
        return prices

    async def _summary(self, db, settings: BotSettings):
        """Portfolio summary for the current mode; live mode values the real
        Binance USDT free balance (never the simulated paper wallet)."""
        prices = await self._price_map()
        usdt: float | None = None
        if settings.mode == "live":
            usdt = await self._live_usdt_balance()
        return await get_portfolio_summary(
            db, settings, prices, mode=settings.mode, usdt_balance=usdt
        )

    async def _live_usdt_balance(self) -> float:
        """Real USDT free balance; 0.0 on failure (sizing then refuses new
        entries instead of guessing) with the reason logged."""
        try:
            balances = await self._market.rest.account_balances()
        except Exception as exc:  # noqa: BLE001 - degraded valuation, honest
            logger.warning("Live balance fetch failed: %s", exc)
            await self._record_error(f"Live balance fetch failed: {exc.__class__.__name__}: {exc}")
            return 0.0
        for balance in balances:
            if balance.asset.upper() == "USDT":
                return balance.free
        return 0.0

    async def _safe_price(self, symbol: str) -> float | None:
        try:
            return await self._market.last_price(symbol)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Price fetch failed for %s: %s", symbol, exc)
            return None

    # --- persistence helpers ---

    def _session(self):
        from app.database import SessionLocal

        return SessionLocal()

    def _apply_settings(self, settings: BotSettings) -> None:
        self._settings = settings
        self._strategy.update_settings(settings)
        self._risk.update_settings(settings)
        engine = self._build_engine(settings)  # may raise: loud, honest failure
        self._engine = engine
        self._trading._engine = engine  # noqa: SLF001 - same engine swap
        self._trading._mode = settings.mode  # noqa: SLF001 - positions reload per mode

    async def _get_state(self, db: AsyncSession) -> BotState:
        state = await db.get(BotState, 1)
        if state is None:
            state = BotState(id=1, status="stopped", mode="paper")
            db.add(state)
            await db.flush()
        return state

    async def _set_status(self, status: str) -> None:
        """Persist the bot status; short retry so a busy database (a concurrent
        cycle commit) can never 500 the stop/emergency control endpoints."""
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                async with self._session() as db:
                    state = await self._get_state(db)
                    state.status = status
                    if status == "stopped":
                        state.stopped_at = utcnow()
                    await db.commit()
                return
            except Exception as exc:  # noqa: BLE001 — control path must survive DB hiccups
                last_exc = exc
                await asyncio.sleep(0.3 * (attempt + 1))
        logger.warning(
            "Could not persist bot status '%s' after retries: %s", status, last_exc
        )

    async def _record_error(self, message: str) -> None:
        async with self._session() as db:
            db.add(ErrorLog(level="ERROR", source="bot_runner", message=message[:500]))
            state = await self._get_state(db)
            state.last_error = message[:500]
            state.last_error_at = utcnow()
            await db.commit()

    async def _record_signal(self, db: AsyncSession, settings: BotSettings, signal, accepted: bool) -> None:
        await self._persist_signal(db, settings, signal, accepted)

    async def _persist_signal(self, db: AsyncSession, settings: BotSettings, signal, accepted: bool) -> int | None:
        row = SignalRecord(
            symbol=signal.symbol,
            direction=signal.direction,
            score=signal.score,
            timeframe=signal.timeframe,
            mode=settings.mode,
            indicators=signal.components,
            reason=signal.reason_text[:500],
            status="executed" if accepted else ("generated" if signal.direction == "LONG" else "rejected"),
        )
        db.add(row)
        await db.flush()
        return row.id


_runner: BotRunner | None = None


def set_runner(runner: BotRunner | None) -> None:
    global _runner
    _runner = runner


def get_runner() -> BotRunner:
    if _runner is None:
        raise RuntimeError("BotRunner is not initialized")
    return _runner


def try_get_runner() -> BotRunner | None:
    return _runner
