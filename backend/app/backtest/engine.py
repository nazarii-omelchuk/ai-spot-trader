"""Causal OHLC replay with shared signal, risk and position lifecycle rules.

Decisions use fully closed configured candles; entries execute at a subsequent
base candle open. OHLC cannot reveal tick order: after checking known opening
gaps, an ambiguous SL/TP candle uses SL first. Trailing ratchets at base close.
These conservative assumptions are persisted with every report.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from app.exchange.filters import FilterError, SymbolInfo, validate_and_round_quantity, validate_notional
from app.market.data import _interval_seconds, validate_candles
from app.risk.manager import RiskManager
from app.schemas import BotSettings
from app.strategy.engine import compute_signal

TF_RULES = {"15m": "15min", "1h": "1h", "4h": "4h"}
DEFAULT_WINDOWS = {"5m": 500, "15m": 300, "1h": 300, "4h": 250}
WARMUP_BARS = 220  # compatibility default for direct callers; service supplies evaluation_start
MAX_EQUITY_POINTS = 500
SECONDS_PER_YEAR = 365.0 * 86400.0


@dataclass(slots=True)
class BacktestTrade:
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    quantity: float
    quote_amount: float
    pnl: float
    pnl_pct: float
    reason: str
    stop_loss: float
    take_profit: float
    score: float
    initial_stop_loss: float = 0.0
    initial_risk_amount: float = 0.0
    fees_paid: float = 0.0


@dataclass(slots=True)
class BacktestReport:
    symbol: str
    timeframe: str
    period_start: str
    period_end: str
    initial_balance: float
    final_equity: float
    total_return_pct: float
    buy_hold_return_pct: float
    total_trades: int
    wins: int
    losses: int
    win_rate_pct: float
    profit_factor: float | None
    avg_rr: float | None
    max_drawdown_pct: float
    sharpe: float | None
    bars_analyzed: int
    signals_generated: int
    equity_curve: list[dict] = field(default_factory=list)
    trades: list[dict] = field(default_factory=list)
    params: dict = field(default_factory=dict)


def configured_intervals(settings: BotSettings) -> dict[str, str]:
    strategy = settings.strategy
    return {"5m": strategy.entry_timeframe, "15m": strategy.confirm_timeframe,
            "1h": strategy.trend_timeframe, "4h": strategy.regime_timeframe}


def execution_interval(settings: BotSettings) -> str:
    # 3m cannot be reconstructed from 5m, including when used as a confirmation TF.
    return "1m" if any(_interval_seconds(tf) % 300 for tf in configured_intervals(settings).values()) else "5m"


def _utc(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def resample_ohlcv(df5: pd.DataFrame, rule: str, *, base_interval: str | None = None) -> pd.DataFrame:
    """Aggregate complete buckets only; discard partial first/last HTF bars."""
    if df5.empty:
        return df5.copy()
    step = pd.Timedelta(seconds=_interval_seconds(base_interval)) if base_interval else (
        pd.Timedelta(seconds=_interval_seconds(df5.attrs["interval"])) if "interval" in df5.attrs
        else df5.index[1] - df5.index[0] if len(df5) > 1 else pd.Timedelta("5min")
    )
    duration = pd.to_timedelta(rule)
    if duration < step or duration % step:
        raise ValueError("Configured timeframe must be an integer multiple of the base candle")
    groups = df5.resample(duration, label="left", closed="left", origin="epoch")
    out = groups.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    counts = groups["close"].count()
    out = out.loc[counts == int(duration / step)].dropna(subset=["close"])
    out["close_time"] = out.index + duration - pd.Timedelta(milliseconds=1)
    out.attrs["duration"] = duration
    return out


def _slice_frames(frames, rules, t, bar_step, windows) -> dict[str, pd.DataFrame]:
    decision = t + bar_step
    out = {}
    for tf, window in windows.items():
        duration = pd.to_timedelta(rules[tf]) if tf in rules else bar_step
        # A bar labeled by its open is visible only when its END <= decision.
        sliced = frames[tf].loc[:decision - duration].iloc[-window:].copy()
        if len(sliced):
            sliced.attrs["closed_through"] = (sliced.index[-1] + duration).isoformat()
        out[tf] = sliced
    return out


def run_backtest(
    symbol: str, df5: pd.DataFrame, settings: BotSettings, initial_balance: float = 100.0,
    every_n_bars: int = 1, windows: dict[str, int] | None = None,
    tf_rules: dict[str, str] | None = None, *, evaluation_start=None,
    evaluation_end=None, base_interval: str | None = None,
    symbol_info: SymbolInfo | None = None,
) -> BacktestReport:
    """Replay a bounded evaluation interval; prior candles are warmup only."""
    if not np.isfinite(initial_balance) or initial_balance <= 0:
        raise ValueError("Initial balance must be positive and finite")
    base_interval = base_interval or execution_interval(settings)
    bar_step = pd.Timedelta(seconds=_interval_seconds(base_interval))
    windows = {**DEFAULT_WINDOWS, **(windows or {})}
    intervals = configured_intervals(settings)
    windows["5m"] = max(windows["5m"], 86400 // _interval_seconds(intervals["5m"]) + 1)
    rules = {key: str(pd.Timedelta(seconds=_interval_seconds(tf))) for key, tf in intervals.items()}
    rules.update(tf_rules or {})
    slippage = getattr(settings.fees, "slippage_bps", 5.0) / 10_000.0
    fee = settings.fees.taker_bps / 10_000.0
    params = {
        "engine_version": "causal_ohlcv_v2", "strategy": settings.strategy.name,
        "settings": settings.model_dump(mode="json"), "base_interval": base_interval,
        "timeframes": intervals, "every_n_bars": max(1, every_n_bars),
        "fee_bps": settings.fees.taker_bps, "slippage_bps": slippage * 10_000,
        "min_signal_score": settings.strategy.min_signal_score,
        "risk_per_trade_pct": settings.risk.risk_per_trade_pct,
        "min_risk_reward": settings.risk.min_risk_reward,
        "single_position": True, "exchange_filters": symbol_info is not None,
        "assumptions": ["closed candles only; next base open entry",
                        "opening gap first; SL first if both intrabar levels touched",
                        "trailing at base candle close; not tick-equivalent",
                        "fees on BUY and SELL; fixed adverse slippage",
                        "equity and drawdown at every base close; no intrabar drawdown",
                        "single symbol; no spread, depth, latency or partial-fill model",
                        "buy-and-hold baseline uses all initial cash and the same costs"],
    }
    if df5 is None or df5.empty or (evaluation_start is None and len(df5) < WARMUP_BARS + 5):
        return _empty_report(symbol, base_interval, initial_balance, params, "insufficient data")
    end = _utc(evaluation_end) if evaluation_end is not None else pd.Timestamp.now(tz="UTC")
    if evaluation_end is not None and end.value % bar_step.value:
        raise ValueError("Evaluation end must align with the base interval")
    df5 = validate_candles(df5, base_interval, as_of=end)
    if df5.empty:
        return _empty_report(symbol, base_interval, initial_balance, params, "no closed candles")
    if evaluation_start is None and len(df5) < WARMUP_BARS + 5:
        return _empty_report(symbol, base_interval, initial_balance, params, "insufficient closed data")
    start = _utc(evaluation_start) if evaluation_start is not None else df5.index[WARMUP_BARS]
    if start.value % bar_step.value:
        raise ValueError("Evaluation start must align with the base interval")
    evaluation = df5.loc[(df5.index >= start) & (df5.index + bar_step <= end)]
    if evaluation.empty:
        return _empty_report(symbol, base_interval, initial_balance, params, "empty evaluation interval")
    if evaluation_end is not None and evaluation.index[-1] + bar_step != end:
        raise ValueError("History does not cover the requested evaluation end")
    end = evaluation.index[-1] + bar_step
    if evaluation.index[0] != start:
        raise ValueError("History does not cover the requested evaluation start")
    source = df5.loc[df5.index < end]
    params.update({"evaluation_start": start.isoformat(), "evaluation_end": end.isoformat(),
                   "warmup_start": source.index[0].isoformat(),
                   "warmup_bars": int((source.index < start).sum()),
                   "history_bars": len(source),
                   "data_sha256": hashlib.sha256(source[["open", "high", "low", "close", "volume"]].to_csv(float_format="%.17g").encode()).hexdigest()})
    if symbol_info is not None:
        params["symbol_filters"] = asdict(symbol_info)
    frames = {key: resample_ohlcv(source, rule, base_interval=base_interval) for key, rule in rules.items()}
    risk = RiskManager(settings)
    usdt = initial_balance
    position = pending = None
    peak_equity = initial_balance
    pnl_today = 0.0
    current_day = None
    trades: list[BacktestTrade] = []
    equity_pts = [(start, initial_balance)]
    signals_generated = rejected_entries = 0
    analyzed_entry_bars = 0
    last_decision = None
    cooldown_until = start
    first_i = max(0, source.index.searchsorted(start) - 1)
    for i in range(first_i, len(source)):
        t, bar = source.index[i], source.iloc[i]
        decision_at = t + bar_step
        in_evaluation = t >= start
        if current_day != t.date():
            current_day, pnl_today = t.date(), 0.0

        if pending is not None and position is None and in_evaluation:
            signal = pending
            pending = None
            expired = getattr(signal, "expires_at", None)
            market_price = float(bar["open"])
            fill = market_price * (1 + slippage)
            signal_state = dict(getattr(signal, "strategy_state", {}) or {})
            dip_low = signal_state.get("dip_low")
            atr = getattr(signal, "atr", 0.0)
            invalidated = dip_low is not None and market_price <= float(dip_low)
            chased = atr > 0 and market_price > signal.entry_price + settings.strategy.max_entry_chase_atr * atr
            decision = risk.check_entry(
                balance_usdt=usdt, open_positions=0, open_symbols=set(), equity_peak=peak_equity,
                equity_now=usdt, realized_pnl_today=pnl_today, symbol=symbol,
                entry_price=market_price, stop_loss=signal.stop_loss or 0.0,
                take_profit=signal.take_profit or 0.0, symbol_info=symbol_info,
                emergency_stop=False, bot_running=True,
            )
            if (expired is not None and t >= _utc(expired)) or invalidated or chased or not decision.allowed or not (0 < (signal.stop_loss or 0) < fill < (signal.take_profit or 0)):
                rejected_entries += 1
            else:
                quantity = decision.position_quote / fill
                try:
                    if symbol_info is not None:
                        quantity = validate_and_round_quantity(symbol_info, quantity)
                        validate_notional(symbol_info, quantity, fill)
                except FilterError:
                    rejected_entries += 1
                    quantity = 0.0
                quote = round(quantity * fill, 8)
                if quote > usdt + 1e-8:
                    raise ValueError("Risk decision exceeded available cash")
                net_quantity = quantity * (1 - fee)
                state = signal_state
                hold_bars = state.get("max_holding_bars")
                hold_until = t + pd.Timedelta(seconds=_interval_seconds(state.get("confirm_timeframe", intervals["15m"])) * int(hold_bars)) if hold_bars else None
                if hold_until is not None:
                    state["max_hold_until"] = hold_until.isoformat()
                position = {"entry": fill, "qty": net_quantity, "quote": quote,
                            "sl": signal.stop_loss, "initial_sl": signal.stop_loss,
                            "tp": signal.take_profit, "risk": fill - signal.stop_loss,
                            "trailed": False, "score": signal.score, "entry_time": t,
                            "buy_fee": quantity * fill * fee, "state": state, "hold_until": hold_until} if quantity > 0 else None
                usdt = round(usdt - quote, 8)

        if position is not None and in_evaluation:
            o, h, low = float(bar["open"]), float(bar["high"]), float(bar["low"])
            exit_price, reason, exit_time = None, "", decision_at
            if position["sl"] is not None and o <= position["sl"]:
                exit_price, reason, exit_time = o, "trailing stop" if position["trailed"] else "stop loss", t
            elif position["tp"] is not None and o >= position["tp"]:
                exit_price, reason, exit_time = o, "take profit", t
            elif position["hold_until"] is not None and t >= position["hold_until"]:
                exit_price, reason, exit_time = o, "holding timeout", t
            elif position["sl"] is not None and low <= position["sl"]:
                exit_price, reason = position["sl"], "trailing stop" if position["trailed"] else "stop loss"
            elif position["tp"] is not None and h >= position["tp"]:
                exit_price, reason = position["tp"], "take profit"
            if exit_price is not None:
                state = position["state"]
                usdt, pnl = _close_position(position, exit_price, exit_time, reason, trades, usdt, fee, slippage)
                pnl_today += pnl
                cooldown_until = exit_time + pd.Timedelta(seconds=_interval_seconds(state.get("entry_timeframe", intervals["5m"])) * int(state.get("reentry_cooldown_bars", 0)))
                position = None

        if position is not None:
            from app.trading.lifecycle import advance_stop
            position["sl"], position["trailed"], position["state"] = advance_stop(
                entry_price=position["entry"], stop_loss=position["sl"], initial_risk=position["risk"],
                price=float(bar["close"]), quantity=position["qty"], cost_basis=position["quote"],
                fee_bps=settings.fees.taker_bps, slippage_bps=slippage * 10_000,
                strategy_state=position["state"], trailing_active=position["trailed"],
            )

        equity_now = usdt + (position["qty"] * float(bar["close"]) if position else 0.0)
        if in_evaluation:
            peak_equity = max(peak_equity, equity_now)
            equity_pts.append((decision_at, equity_now))
        entry_duration = pd.to_timedelta(rules["5m"])
        if decision_at.value % entry_duration.value or decision_at == last_decision or decision_at >= end:
            continue
        last_decision = decision_at
        evaluate_now = analyzed_entry_bars % max(1, every_n_bars) == 0
        analyzed_entry_bars += 1
        if not evaluate_now or position is not None or decision_at < cooldown_until:
            continue
        slices = _slice_frames(frames, rules, t, bar_step, windows)
        if any(len(frame) < min(50, windows[key]) for key, frame in slices.items()):
            continue
        signal = compute_signal(symbol, slices, settings)
        if signal is not None and signal.direction == "LONG" and signal.score >= settings.strategy.min_signal_score:
            signals_generated += 1
            pending = signal

    if position is not None:
        usdt, _ = _close_position(position, float(evaluation.iloc[-1]["close"]), end, "end of data", trades, usdt, fee, slippage)
    # One sample per timestamp: final liquidation replaces the last mark-to-market.
    equity_pts[-1] = (end, usdt)
    params["rejected_entries"] = rejected_entries
    return _build_report(symbol=symbol, settings=settings, df5=evaluation, warmup=0,
                         trades=trades, equity_pts=equity_pts, usdt=usdt,
                         initial_balance=initial_balance, bars_analyzed=len(evaluation),
                         signals_generated=signals_generated, extra_params=params,
                         base_interval=base_interval)


def _empty_report(symbol, timeframe, balance, params, error):
    return BacktestReport(symbol, timeframe, "", "", balance, balance, 0.0, 0.0, 0, 0, 0,
                          0.0, None, None, 0.0, None, 0, 0, params={**params, "error": error})


def _close_position(position, exit_price, exit_time, reason, trades, usdt, fee, slippage):
    fill = exit_price * (1 - slippage)
    proceeds = position["qty"] * fill
    sell_fee = proceeds * fee
    pnl = proceeds - sell_fee - position["quote"]
    initial_stop = position.get("initial_sl", position["sl"])
    trades.append(BacktestTrade(
        entry_time=position["entry_time"].isoformat(), exit_time=exit_time.isoformat(),
        entry_price=position["entry"], exit_price=fill, quantity=position["qty"],
        quote_amount=position["quote"], pnl=pnl, pnl_pct=pnl / position["quote"] * 100,
        reason=reason, stop_loss=position["sl"] or 0.0, take_profit=position["tp"] or 0.0,
        score=position["score"], initial_stop_loss=initial_stop or 0.0,
        initial_risk_amount=max(0.0, position["entry"] - (initial_stop or 0.0)) * position["qty"],
        fees_paid=position.get("buy_fee", 0.0) + sell_fee,
    ))
    return round(usdt + proceeds - sell_fee, 8), pnl


def _build_report(*, symbol, settings, df5, warmup, trades, equity_pts, usdt,
                  initial_balance, bars_analyzed, signals_generated, extra_params,
                  base_interval="5m") -> BacktestReport:
    wins = [trade for trade in trades if trade.pnl > 0]
    losses = [trade for trade in trades if trade.pnl <= 0]
    gross_loss = abs(sum(trade.pnl for trade in losses))
    equities = pd.Series([value for _, value in equity_pts], dtype=float)
    peaks = equities.cummax()
    max_dd = float(((peaks - equities) / peaks.where(peaks > 0) * 100).max()) if len(equities) else 0.0
    returns = equities.pct_change().dropna()
    sharpe = float(returns.mean() / returns.std() * (SECONDS_PER_YEAR / _interval_seconds(base_interval)) ** 0.5) if len(returns) > 1 and returns.std() > 0 else None
    rr = [trade.pnl / trade.initial_risk_amount for trade in trades if trade.initial_risk_amount > 0]
    evaluation = df5.iloc[warmup:]
    fee = settings.fees.taker_bps / 10_000
    slippage = getattr(settings.fees, "slippage_bps", 5.0) / 10_000
    buy_hold = ((float(evaluation.iloc[-1]["close"]) * (1 - slippage) * (1 - fee) ** 2)
                / (float(evaluation.iloc[0]["open"]) * (1 + slippage)) - 1) * 100 if len(evaluation) else 0.0
    indices = np.unique(np.linspace(0, len(equity_pts) - 1, min(len(equity_pts), MAX_EQUITY_POINTS), dtype=int))
    sampled = [equity_pts[int(i)] for i in indices]
    return BacktestReport(
        symbol=symbol, timeframe=base_interval, period_start=equity_pts[0][0].isoformat(),
        period_end=equity_pts[-1][0].isoformat(), initial_balance=initial_balance,
        final_equity=round(usdt, 8), total_return_pct=round((usdt / initial_balance - 1) * 100, 6),
        buy_hold_return_pct=round(buy_hold, 6), total_trades=len(trades), wins=len(wins), losses=len(losses),
        win_rate_pct=round(len(wins) / len(trades) * 100, 3) if trades else 0.0,
        profit_factor=round(sum(trade.pnl for trade in wins) / gross_loss, 6) if gross_loss > 0 else None,
        avg_rr=round(float(np.mean(rr)), 6) if rr else None, max_drawdown_pct=round(max_dd, 6),
        sharpe=round(sharpe, 6) if sharpe is not None and np.isfinite(sharpe) else None,
        bars_analyzed=bars_analyzed, signals_generated=signals_generated,
        equity_curve=[{"t": t.isoformat(), "v": round(value, 8)} for t, value in sampled],
        trades=[asdict(trade) for trade in trades],
        params={**extra_params, "equity_points_full": len(equity_pts), "equity_points_displayed": len(sampled)},
    )
