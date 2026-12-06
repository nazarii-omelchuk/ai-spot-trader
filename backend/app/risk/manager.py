"""Risk Manager: position sizing and trade gates (master prompt section 6).

Every candidate trade must pass :meth:`RiskManager.check_entry` before the
executor may act. The manager never touches the exchange directly.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from app.exchange.filters import FilterError, SymbolInfo
from app.exchange.filters import validate_and_round_quantity, validate_notional
from app.market.universe import is_stable_quote
from app.schemas import BotSettings
from app.risk.costs import net_risk_reward, proceeds_per_quote


@dataclass(slots=True)
class RiskDecision:
    allowed: bool
    reason: str
    position_quote: float = 0.0  # USDT committed to the position
    quantity: float = 0.0
    stop_loss: float | None = None
    take_profit: float | None = None
    expected_rr: float | None = None


class RiskManager:
    def __init__(self, bot_settings: BotSettings) -> None:
        self._settings = bot_settings

    def update_settings(self, bot_settings: BotSettings) -> None:
        self._settings = bot_settings

    @property
    def settings(self) -> BotSettings:
        return self._settings

    # ------------------------------------------------------------------ #
    # Position sizing
    # ------------------------------------------------------------------ #

    def position_size(
        self,
        balance_usdt: float,
        entry_price: float,
        stop_loss_price: float,
        *,
        equity_now: float | None = None,
    ) -> float:
        """Quote amount committed so that hitting SL loses ~risk_per_trade_pct.

        Position Size = (risk% of balance) / (SL distance % of entry),
        then capped by the USDT reserve.
        """
        equity = balance_usdt if equity_now is None else equity_now
        if not all(math.isfinite(v) for v in (balance_usdt, entry_price, stop_loss_price, equity)):
            return 0.0
        if balance_usdt <= 0 or equity <= 0 or not 0 < stop_loss_price < entry_price:
            return 0.0
        loss_fraction = 1 - proceeds_per_quote(entry_price, stop_loss_price,
                                               self._settings.fees.taker_bps,
                                               self._settings.fees.slippage_bps)
        if not math.isfinite(loss_fraction) or loss_fraction <= 0:
            return 0.0
        risk = self._settings.risk
        risk_amount = equity * (risk.risk_per_trade_pct / 100.0)
        quote = risk_amount / loss_fraction
        # Never exceed the tradeable part of the balance (reserve untouched).
        reserve = equity * (risk.usdt_reserve_pct / 100.0)
        tradeable = max(0.0, balance_usdt - reserve)
        return math.floor(min(quote, tradeable) * 1e8) / 1e8

    def expected_rr_after_fees(
        self,
        entry_price: float,
        take_profit: float,
        stop_loss: float,
    ) -> float | None:
        """Risk/Reward with round-trip taker fees and slippage buffer included."""
        return net_risk_reward(entry_price, stop_loss, take_profit,
                               self._settings.fees.taker_bps, self._settings.fees.slippage_bps)

    # ------------------------------------------------------------------ #
    # Entry gate
    # ------------------------------------------------------------------ #

    def check_entry(
        self,
        *,
        balance_usdt: float,
        open_positions: int,
        open_symbols: set[str],
        equity_peak: float,
        equity_now: float,
        realized_pnl_today: float,
        symbol: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        symbol_info: SymbolInfo | None = None,
        emergency_stop: bool = False,
        bot_running: bool = False,
    ) -> RiskDecision:
        risk = self._settings.risk

        if not all(math.isfinite(v) for v in (balance_usdt, equity_now, equity_peak,
                    realized_pnl_today, entry_price, stop_loss, take_profit)):
            return RiskDecision(False, "Non-finite risk inputs")
        if equity_now <= 0:
            return RiskDecision(False, "Portfolio equity unavailable")

        if emergency_stop:
            return RiskDecision(False, "Emergency stop is active")
        if not bot_running:
            return RiskDecision(False, "Bot is not running")

        # Stablecoin gate --------------------------------------------------
        # The bot never trades dollar-pegged assets (no edge, no volatility);
        # this is the hard barrier behind the watchlist universe filter.
        if is_stable_quote(symbol):
            return RiskDecision(False, f"{symbol} is a stablecoin pair - never traded")

        # Portfolio gates -------------------------------------------------
        if open_positions >= risk.max_open_positions:
            return RiskDecision(
                False, f"Max open positions reached ({open_positions}/{risk.max_open_positions})"
            )
        if symbol in open_symbols:
            return RiskDecision(False, f"Position on {symbol} already open")

        # Drawdown gate ---------------------------------------------------
        if equity_peak > 0 and equity_now < equity_peak * (1 - risk.max_drawdown_pct / 100.0):
            return RiskDecision(
                False,
                f"Max drawdown {risk.max_drawdown_pct}% breached "
                f"(equity {equity_now:.2f} vs peak {equity_peak:.2f})",
            )

        # Daily loss gate -------------------------------------------------
        if realized_pnl_today < 0:
            # Removing realized PnL approximates start-of-day equity without
            # changing the denominator whenever free cash is allocated.
            day_equity = max(equity_now - realized_pnl_today, 1e-9)
            daily_loss_pct = abs(realized_pnl_today) / day_equity * 100.0
            if daily_loss_pct >= risk.max_daily_loss_pct:
                return RiskDecision(
                    False,
                    f"Daily loss limit {risk.max_daily_loss_pct}% reached "
                    f"({daily_loss_pct:.2f}%)",
                )

        # Price sanity ------------------------------------------------------
        if entry_price <= 0 or stop_loss <= 0 or take_profit <= 0:
            return RiskDecision(False, "Invalid prices")
        if not (stop_loss < entry_price < take_profit):
            return RiskDecision(False, "SL/TP do not bracket the entry price")

        # Fees-aware RR gate ----------------------------------------------
        rr = self.expected_rr_after_fees(entry_price, take_profit, stop_loss)
        if rr is None or rr < risk.min_risk_reward:
            return RiskDecision(
                False, f"Risk/Reward {rr} below minimum {risk.min_risk_reward}"
            )

        # Position sizing ---------------------------------------------------
        quote = self.position_size(balance_usdt, entry_price, stop_loss, equity_now=equity_now)
        if quote <= 0:
            return RiskDecision(False, "Position size computed as zero")

        if symbol_info is not None:
            try:
                quantity = validate_and_round_quantity(symbol_info, quote / entry_price)
                validate_notional(symbol_info, quantity, entry_price)
            except FilterError as exc:
                return RiskDecision(False, f"Exchange filter: {exc}")
            quote = round(quantity * entry_price, 8)
        else:
            quantity = quote / entry_price

        return RiskDecision(
            allowed=True,
            reason="ok",
            position_quote=quote,
            quantity=quantity,
            stop_loss=stop_loss,
            take_profit=take_profit,
            expected_rr=rr,
        )


def today_utc_start() -> dt.datetime:
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)
