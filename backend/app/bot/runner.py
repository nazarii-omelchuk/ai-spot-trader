"""Bot Runner: the 24/7 trading loop with risk-gated execution.

States: stopped -> starting -> running -> stopping -> stopped.
Emergency stop flattens positions and blocks new trades until explicitly cleared.

The runner never trusts cached settings: every cycle re-reads BotSettings and
BotState from the DB. Unhandled cycle errors are logged to ErrorLog and the
loop keeps running (no unbounded auto-spend, no silent death).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import time

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.exchange.filters import FilterError, SymbolInfo
from app.market.data import MarketDataService
from app.market.universe import is_stable_quote
from app.models import BotState, ErrorLog, Position, SignalRecord, Setting, Trade, utcnow
from app.portfolio.manager import (
    get_portfolio_summary,
    write_equity_snapshot,
)
from app.risk.manager import RiskManager
from app.schemas import BotSettings
from app.services.settings import get_bot_settings
from app.strategy.engine import StrategyEngine, timeframe_seconds
from app.trading.live import LiveEngine, LiveOrderError
from app.trading.manager import TradingManager
from app.trading.paper import InsufficientFunds, PaperEngine

logger = logging.getLogger(__name__)

SNAPSHOT_INTERVAL_SEC = 300
WATCHLIST_REFRESH_SEC = 900
CYCLE_INTERVAL_SEC = 30
SYMBOLS_PER_CYCLE = 20
_MIN_SCORE_TO_RECORD = 50.0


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

        Constructing an engine permits reconciliation/liquidation. New BUYs
        additionally require the environment kill-switch at start and entry;
        turning that switch off must never prevent closing a live position.
        """
        from app.config import settings as app_config

        if settings.mode == "live":
            if not app_config.binance_configured:
                raise RuntimeError(
                    "Live reconciliation requires configured Binance API keys."
                )
            return LiveEngine(rest=self._market.rest, fee_bps=settings.fees.taker_bps,
                              slippage_bps=settings.fees.slippage_bps)
        return PaperEngine(fee_bps=settings.fees.taker_bps, slippage_bps=settings.fees.slippage_bps)

    async def start(self) -> tuple[bool, str]:
        if self._emergency_event.is_set():
            return False, "Emergency stop is active - clear it first"
        if self.is_running:
            return False, "Bot is already running"

        async with self._session() as db:
            state = await self._get_state(db)
            settings = await get_bot_settings(db)
            if state.emergency_stop:
                self._emergency_event.set()
                return False, "Emergency stop is active - clear it first"
            other_mode = await db.scalar(select(Position.id).where(
                Position.status == "open", Position.mode != settings.mode).limit(1))
            if other_mode is not None:
                return False, "Open positions from another mode require reconciliation before starting"
            # Defense in depth: the API endpoint already refuses live starts
            # without the env flag / keys; the runner refuses again.
            if settings.mode == "live":
                from app.config import settings as app_config

                if not app_config.live_trading_enabled:
                    return False, "Live trading is disabled (LIVE_TRADING_ENABLED=false)"
                if not app_config.binance_configured:
                    return False, "Live mode requires Binance API keys"
            self._apply_settings(settings)
            await self._trading.reconcile(db)
            if settings.mode == "live" and await self._engine.has_unresolved(db):
                return False, "Resolve outstanding exchange orders or protection failures before starting"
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
                await asyncio.wait_for(asyncio.shield(self._task), timeout=10)
            except asyncio.TimeoutError:
                return False, "Stop requested; waiting for in-flight execution to finish"
        self._task = None
        await self._set_status("stopped")
        logger.info("Bot stopped")
        return True, "Bot stopped"

    async def emergency_stop(self) -> tuple[bool, str]:
        """Flatten all open positions and halt trading until cleared."""
        self._emergency_event.set()
        self._stop_event.set()
        # Durable BEFORE awaiting any exchange/reconciliation work. A timeout,
        # request cancellation or process restart must not re-enable entries.
        async with self._session() as db:
            state = await self._get_state(db)
            state.emergency_stop = True
            state.status = "emergency_stopped"
            state.last_error = "Emergency stop requested; execution reconciliation pending"
            state.last_error_at = utcnow()
            await db.commit()
        if self._task is not None:
            # Do not cancel an in-flight exchange order: await its reconciliation
            # and then flatten the persisted, current-mode portfolio.
            try:
                await asyncio.wait_for(asyncio.shield(self._task), timeout=60)
            except asyncio.TimeoutError:
                return False, "Emergency requested; waiting for in-flight execution to finish"
            self._task = None
        # One session for reload + close + state: keeps ORM objects attached
        # and covers the case where the bot was stopped or the process restarted.
        reconciliation_error = None
        try:
            async with self._session() as db:
                self._apply_settings(await get_bot_settings(db))
                try:
                    await self._trading.reconcile(db)
                except Exception as exc:
                    # One unknown order must not prevent independent positions
                    # from closing. Each engine close settles its own intents
                    # and native protection before submitting a market SELL.
                    reconciliation_error = str(exc)
                    logger.exception("Emergency reconciliation incomplete; attempting independent closures")
                    await db.rollback()
                await self._trading.reload_from_db(db)
                prices = {
                    s: await self._safe_price(s) for s in self._trading.open_symbols()
                }
                closed = await self._trading.close_all(db, prices, "EMERGENCY STOP")
                state = await self._get_state(db)
                state.status = "emergency_stopped"
                state.emergency_stop = True
                state.last_error = (f"Emergency reconciliation incomplete: {reconciliation_error}"
                                    if reconciliation_error else "Emergency stop triggered by user")
                state.last_error_at = utcnow()
                await db.commit()
        except Exception as exc:
            logger.exception("Emergency remains active: reconciliation or liquidation failed")
            return False, f"Emergency remains active; reconciliation/closure required: {exc}"
        logger.warning("EMERGENCY STOP: closed %s position(s)", len(closed))
        remaining = len(self._trading.positions)
        if reconciliation_error:
            return False, (f"Emergency remains active: closed {len(closed)} position(s); "
                           f"{remaining} remain; reconciliation required: {reconciliation_error}")
        if remaining:
            return False, f"Emergency active: closed {len(closed)} position(s); {remaining} still require reconciliation/closure"
        return True, f"Emergency stop: closed {len(closed)} position(s)"

    async def clear_emergency(self) -> tuple[bool, str]:
        if not self._emergency_event.is_set() and not await self._db_emergency_flag():
            return False, "Emergency stop is not active"
        async with self._session() as db:
            self._apply_settings(await get_bot_settings(db))
            await self._trading.reconcile(db)
            if await db.scalar(select(Position.id).where(Position.status == "open").limit(1)):
                return False, "Emergency positions remain open; reconcile and close them before clearing"
            if self._settings.mode == "live" and await self._engine.has_unresolved(db):
                return False, "Unresolved exchange orders prevent clearing emergency"
            state = await self._get_state(db)
            state.emergency_stop = False
            state.status = "stopped"
            state.last_error = None
            await db.commit()
        self._emergency_event.clear()
        logger.info("Emergency stop cleared")
        return True, "Emergency stop cleared"

    async def _db_emergency_flag(self) -> bool:
        async with self._session() as db:
            state = await self._get_state(db)
            return bool(state.emergency_stop)

    async def apply_settings(self, settings: BotSettings) -> None:
        # Running cycles own an immutable settings snapshot. A settings API
        # request must not swap fees/risk/engine halfway through an awaited BUY.
        if self.is_running:
            return
        async with self._trading.execution_lock:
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
        if not self._emergency_event.is_set():
            await self._set_status("stopped")

    async def _cycle(self) -> None:
        async with self._session() as db:
            settings = await get_bot_settings(db)
            self._apply_settings(settings)
            state = await self._get_state(db)
            # Refresh the in-memory open positions so every mutation in this
            # cycle (SL/TP/trailing) happens on objects attached to THIS
            # session and is persisted by the commit below.
            await self._trading.reconcile(db)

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
        for symbol in window:
            if self._stop_event.is_set() or self._emergency_event.is_set() or state.emergency_stop:
                break
            if symbol in self._trading.open_symbols():
                continue
            signal = await self._strategy.analyze_symbol(symbol)
            if signal is None:
                continue
            guard = await self._signal_guard(db, settings.mode, symbol)
            candle = signal.candle_closed_at.isoformat() if signal.candle_closed_at else None
            if candle and guard.value.get("last_candle") == candle:
                continue
            accepted = False
            if signal.direction == "LONG" and signal.score >= settings.strategy.min_signal_score:
                accepted = await self._open_position(db, settings, signal)
            if not accepted and (signal.score >= _MIN_SCORE_TO_RECORD or signal.reasons):
                await self._record_signal(db, settings, signal, accepted)
            if candle:
                guard.value = {**guard.value, "last_candle": candle,
                               **({"entered_at": utcnow().isoformat()} if accepted else {})}
                await db.flush()

    async def _signal_guard(self, db, mode: str, symbol: str) -> Setting:
        key = f"signal_guard:{mode}:{symbol}"
        row = await db.scalar(select(Setting).where(Setting.key == key))
        if row is None:
            row = Setting(key=key, value={})
            db.add(row)
            await db.flush()
        return row

    async def _open_position(self, db: AsyncSession, settings: BotSettings, signal,
                             decision=None, info=None) -> bool:
        async with self._trading.execution_lock:
            return await self._open_position_locked(db, settings, signal)

    async def _open_position_locked(self, db, settings, signal) -> bool:
        def reject(reason: str) -> bool:
            signal.phase = "blocked"
            signal.reasons.append(reason)
            return False

        now = dt.datetime.now(dt.timezone.utc)
        if signal.expires_at and now >= signal.expires_at:
            return reject("signal expired before execution")
        if self._stop_event.is_set() or self._emergency_event.is_set():
            return reject("bot stopping or emergency active")
        state = await self._get_state(db)
        if state.emergency_stop:
            return reject("persisted emergency stop is active")
        if settings.mode == "live":
            from app.config import settings as app_config
            if not app_config.live_trading_enabled or not app_config.binance_configured:
                return reject("new live entries are disabled by the environment")
        last_closed = await db.scalar(select(Position.closed_at).where(
            Position.symbol == signal.symbol, Position.mode == settings.mode,
            Position.closed_at.is_not(None)).order_by(Position.closed_at.desc()).limit(1))
        if last_closed:
            cooldown = timeframe_seconds(settings.strategy.entry_timeframe) * settings.strategy.reentry_cooldown_bars
            if now.replace(tzinfo=None) < last_closed.replace(tzinfo=None) + dt.timedelta(seconds=cooldown):
                return reject("re-entry cooldown after the last closed position")
        if settings.mode == "live" and await self._engine.has_unresolved(db):
            return reject("unresolved exchange execution or protection blocks new entries")
        # Refetch wallet/equity immediately before EVERY entry, including later
        # candidates in the same cycle; manager lock serializes manual exits.
        await self._trading.reload_from_db(db)
        try:
            summary = await self._summary(db, settings, require_prices=True)
        except Exception as exc:
            return reject(f"portfolio valuation unavailable: {exc}")
        try:
            await self._market.ensure_symbol_infos([signal.symbol])
        except Exception as exc:
            return reject(f"exchange filters unavailable: {exc.__class__.__name__}")
        info = self._market.symbol_infos.get(signal.symbol)
        if info is None:
            return reject("exchange filters unavailable for symbol")
        try:
            quote_requested = time.monotonic()
            book = await self._market.rest.book_ticker(signal.symbol)
            if time.monotonic() - quote_requested > 2.0:
                return reject("current quote request exceeded the 2-second freshness limit")
            bid, ask = float(book["bid"]), float(book["ask"])
            if not all(math.isfinite(v) and v > 0 for v in (bid, ask)) or bid > ask:
                return reject("invalid current bid/ask")
            spread = (ask - bid) / ((ask + bid) / 2) * 10000
            if spread > settings.strategy.max_spread_bps:
                return reject(f"spread {spread:.1f} bps exceeds configured limit")
            price = ask
        except Exception as exc:
            return reject(f"current bid/ask unavailable: {exc.__class__.__name__}")
        if signal.atr > 0 and price > signal.entry_price + settings.strategy.max_entry_chase_atr * signal.atr:
            return reject("entry price has moved beyond the maximum ATR chase distance")
        dip_low = signal.strategy_state.get("dip_low")
        if dip_low is not None and price <= float(dip_low):
            return reject("current price invalidated the fixed pullback low")
        decision = self._risk.check_entry(balance_usdt=summary.usdt_balance,
            open_positions=summary.open_positions, open_symbols=self._trading.open_symbols(),
            equity_peak=0.0, equity_now=summary.total_value,
            realized_pnl_today=summary.realized_pnl_today, symbol=signal.symbol,
            entry_price=price, stop_loss=signal.stop_loss or 0.0,
            take_profit=signal.take_profit or 0.0, symbol_info=info,
            emergency_stop=self._emergency_event.is_set(), bot_running=not self._stop_event.is_set())
        if decision.allowed:
            decision = await self._drawdown_gate(db, settings, summary, decision)
        if not decision.allowed:
            return reject(f"risk: {decision.reason}")
        signal.net_rr = decision.expected_rr
        if signal.expires_at and dt.datetime.now(dt.timezone.utc) >= signal.expires_at:
            return reject("signal expired during pre-trade checks")
        if self._stop_event.is_set() or self._emergency_event.is_set():
            return reject("bot stopping or emergency active before execution")
        if time.monotonic() - quote_requested > 2.0:
            return reject("current quote expired during pre-trade checks")
        try:
            position = await self._engine.open_long(
                db,
                symbol=signal.symbol,
                quote_amount=decision.position_quote,
                market_price=price,
                stop_loss=decision.stop_loss or signal.stop_loss,
                take_profit=decision.take_profit or signal.take_profit,
                symbol_info=info,
                reason=f"signal {signal.score:.0f}: {signal.reason_text[:180]}",
                mode=settings.mode,
                strategy_state=signal.strategy_state,
                min_net_rr=settings.risk.min_risk_reward,
                max_risk_amount=summary.total_value * settings.risk.risk_per_trade_pct / 100.0,
            )
        except InsufficientFunds as exc:
            logger.warning("Open %s rejected: %s", signal.symbol, exc)
            return reject(f"execution: {exc}")
        except (ValueError, FilterError, LiveOrderError) as exc:
            logger.warning("Open %s rejected: %s", signal.symbol, exc)
            return reject(f"execution: {exc}")
        except Exception:  # noqa: BLE001
            logger.exception("Open %s failed", signal.symbol)
            return reject("execution failed; inspect system errors before retrying")
        self._trading.register(position)
        signal.phase = "executed"
        signal_id = await self._persist_signal(db, settings, signal, accepted=True)
        await db.execute(update(Trade).where(Trade.position_id == position.id,
            Trade.side == "BUY", Trade.signal_id.is_(None)).values(signal_id=signal_id))
        await db.flush()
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
        if settings.scanner.quote_asset != "USDT":
            self._watchlist = []
            logger.error("Only USDT quote accounting is supported; scanner is disabled")
            return
        try:
            tickers = await self._market.rest.ticker_24h()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Watchlist refresh failed: %s", exc)
            return
        usdt = [
            t
            for t in tickers
            if t.symbol.endswith(settings.scanner.quote_asset)
            and not is_stable_quote(t.symbol)
            and t.quote_volume >= settings.scanner.min_quote_volume_24h
        ]
        usdt.sort(key=lambda t: t.quote_volume, reverse=True)
        self._watchlist = [t.symbol for t in usdt[: settings.scanner.max_watchlist]]
        self._watch_cursor = 0
        # Ensure we have filters for the symbols we may trade.
        top = self._watchlist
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

    async def _summary(self, db, settings: BotSettings, *, require_prices: bool = False):
        """Portfolio summary for the current mode; live mode values the real
        Binance USDT free balance (never the simulated paper wallet)."""
        prices = await self._price_map()
        missing = self._trading.open_symbols() - prices.keys()
        if require_prices and missing:
            raise RuntimeError("Fresh prices missing for " + ", ".join(sorted(missing)))
        usdt: float | None = None
        if settings.mode == "live":
            usdt = await self._live_usdt_balance()
        return await get_portfolio_summary(
            db, settings, prices, mode=settings.mode, usdt_balance=usdt
        )

    async def _live_usdt_balance(self) -> float:
        """Require a real balance; an outage must not become zero-valued equity."""
        try:
            balances = await self._market.rest.account_balances()
        except Exception as exc:
            logger.warning("Live balance fetch failed: %s", exc)
            # The caller may own a write transaction (e.g. signal guard). Never
            # open another writer to log here: SQLite would wait on ourselves.
            raise RuntimeError("Live balance unavailable; valuation and entries blocked") from exc
        for balance in balances:
            if balance.asset.upper() == "USDT":
                if not math.isfinite(balance.free) or balance.free < 0:
                    raise RuntimeError("Invalid live USDT balance")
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
            indicators={**signal.components, "strategy": settings.strategy.name,
                "phase": signal.phase,
                "strength": "strong" if signal.score >= settings.strategy.strong_signal_score else (
                    "standard" if signal.score >= settings.strategy.min_signal_score else "weak"),
                "candle_time": signal.candle_closed_at.isoformat() if signal.candle_closed_at else None,
                "dip_atr": signal.dip_atr, "entry_price": signal.entry_price,
                "stop_loss": signal.stop_loss, "take_profit": signal.take_profit,
                "net_rr": signal.net_rr},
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
