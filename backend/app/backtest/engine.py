"""Backtest engine: walk-forward simulation of the live strategy on history.

Uses the exact same `compute_signal` + `RiskManager.position_size` + fee/
slippage math as the live paper engine, so backtest results are comparable.

Simplifications (documented, deterministic):
- One symbol per run, one open position at a time; the daily-loss and
  drawdown gates still apply to the single equity line.
- Decisions are made at bar close; fills happen at the next bar's open
  (no lookahead). SL/TP are evaluated on every bar's high/low; when both are
  touched in one bar the stop loss wins (pessimistic).
- No exchange filters (LOT_SIZE/NOTIONAL) — quantities are not rounded.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd

from app.risk.manager import RiskManager
from app.schemas import BotSettings
from app.strategy.engine import compute_signal

TF_RULES: dict[str, str] = {"15m": "15min", "1h": "1h", "4h": "4h"}
DEFAULT_WINDOWS = {"5m": 500, "15m": 300, "1h": 300, "4h": 250}
WARMUP_BARS = 220  # 5m bars needed before the first evaluation
SLIPPAGE_BPS = 5.0
BARS_PER_YEAR_5M = 105_120.0
MAX_EQUITY_POINTS = 500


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


def resample_ohlcv(df5: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Aggregate 5m OHLCV into a higher timeframe (label = bar open time)."""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    out = df5.resample(rule, label="left", closed="left").agg(agg)
    return out.dropna(subset=["close"])


def run_backtest(
    symbol: str,
    df5: pd.DataFrame,
    settings: BotSettings,
    initial_balance: float = 100.0,
    every_n_bars: int = 1,
    windows: dict[str, int] | None = None,
    tf_rules: dict[str, str] | None = None,
) -> BacktestReport:
    """Run a walk-forward backtest on one 5m OHLCV frame."""
    windows = {**DEFAULT_WINDOWS, **(windows or {})}
    rules = {**TF_RULES, **(tf_rules or {})}
    slippage = SLIPPAGE_BPS / 10_000.0
    fee = settings.fees.taker_bps / 10_000.0
    risk_cfg = settings.risk
    risk = RiskManager(settings)

    if df5 is None or len(df5) < WARMUP_BARS + 5:
        return BacktestReport(
            symbol=symbol, timeframe="5m", period_start="", period_end="",
            initial_balance=initial_balance, final_equity=initial_balance,
            total_return_pct=0.0, buy_hold_return_pct=0.0, total_trades=0,
            wins=0, losses=0, win_rate_pct=0.0, profit_factor=None, avg_rr=None,
            max_drawdown_pct=0.0, sharpe=None, bars_analyzed=0, signals_generated=0,
            params={"error": "insufficient data"},
        )

    df5 = df5[["open", "high", "low", "close", "volume"]].sort_index()
    frames = {"5m": df5, **{tf: resample_ohlcv(df5, rule) for tf, rule in rules.items()}}
    bar_step = df5.index[1] - df5.index[0]

    usdt = initial_balance
    position: dict | None = None
    pending: dict | None = None
    peak_equity = initial_balance
    pnl_today = 0.0
    current_day = None
    trades: list[BacktestTrade] = []
    equity_pts: list[tuple[pd.Timestamp, float]] = [(df5.index[WARMUP_BARS], usdt)]
    signals_generated = 0
    analyze_every = max(1, every_n_bars)
    total_loop = len(df5) - WARMUP_BARS
    sample_every = max(1, -(-total_loop // (MAX_EQUITY_POINTS - 2)))  # ceil div

    for i in range(WARMUP_BARS, len(df5)):
        t = df5.index[i]
        bar = df5.iloc[i]

        # --- day rollover: reset the daily-loss counter --------------------
        day = t.date()
        if current_day is None:
            current_day = day
        elif day != current_day:
            current_day = day
            pnl_today = 0.0

        # --- 1) fill a pending entry at this bar's open --------------------
        if pending is not None and position is None:
            fill = float(bar["open"]) * (1.0 + slippage)
            qty = pending["quote"] / fill
            usdt = round(usdt - pending["quote"], 8)
            position = {
                "entry": round(fill, 8),
                "qty": qty,
                "quote": pending["quote"],
                "sl": pending["sl"],
                "tp": pending["tp"],
                "risk": round(fill - pending["sl"], 8) if pending["sl"] else 0.0,
                "trailed": False,
                "score": pending["score"],
                "entry_time": t,
            }
            pending = None

        # --- 2) manage the open position on this bar -----------------------
        if position is not None:
            o, h, l = float(bar["open"]), float(bar["high"]), float(bar["low"])
            exit_price = None
            reason = ""
            if position["sl"] is not None and l <= position["sl"]:
                # Gap through the stop: fill at the worse of open/stop.
                exit_price = min(o, position["sl"])
                reason = "trailing stop" if position["trailed"] else "stop loss"
            elif position["tp"] is not None and h >= position["tp"]:
                exit_price = max(o, position["tp"])
                reason = "take profit"
            if exit_price is not None:
                usdt, closed_pnl = _close_position(
                    position, exit_price, t, reason, trades, usdt, fee, slippage
                )
                pnl_today += closed_pnl
                position = None

        # --- 3) trailing ratchet on the bar close --------------------------
        if position is not None and position["risk"] > 0:
            close = float(bar["close"])
            if close >= position["entry"] + position["risk"]:
                position["trailed"] = True
            if position["trailed"]:
                new_stop = close - 2.0 * position["risk"]
                if new_stop > position["sl"]:
                    position["sl"] = round(new_stop, 8)

        # --- 4) equity bookkeeping -----------------------------------------
        equity_now = usdt + (position["qty"] * float(bar["close"]) if position else 0.0)
        peak_equity = max(peak_equity, equity_now)
        if (i - WARMUP_BARS) % sample_every == 0:
            equity_pts.append((t, equity_now))

        # --- 5) evaluate a new entry at this bar's close --------------------
        if (
            position is None
            and pending is None
            and (i - WARMUP_BARS) % analyze_every == 0
            and _daily_gate_ok(pnl_today, equity_now, risk_cfg.max_daily_loss_pct)
            and _drawdown_gate_ok(equity_now, peak_equity, risk_cfg.max_drawdown_pct)
        ):
            slices = _slice_frames(frames, rules, t, bar_step, windows)
            # The strategy needs >= 50 bars on every timeframe; skipping here
            # avoids a pointless (and noisy) computation for early bars.
            if min(len(slices["15m"]), len(slices["1h"]), len(slices["4h"])) >= 50:
                signal = compute_signal(symbol, slices, settings)
            else:
                signal = None
            if (
                signal is not None
                and signal.direction == "LONG"
                and signal.score >= settings.strategy.min_signal_score
            ):
                signals_generated += 1
                quote = risk.position_size(
                    equity_now, signal.entry_price, signal.stop_loss or 0.0
                )
                if quote > 0:
                    pending = {
                        "quote": quote,
                        "sl": signal.stop_loss,
                        "tp": signal.take_profit,
                        "score": signal.score,
                    }

    # --- end of data: close any open position at the last close ------------
    last_t = df5.index[-1]
    last_close = float(df5["close"].iloc[-1])
    if position is not None:
        usdt, _ = _close_position(
            position, last_close, last_t, "end of data", trades, usdt, fee, slippage
        )
        position = None
    # A pending (not yet filled) entry is simply discarded.

    equity_pts.append((last_t, usdt))
    return _build_report(
        symbol=symbol,
        settings=settings,
        df5=df5,
        warmup=WARMUP_BARS,
        trades=trades,
        equity_pts=equity_pts,
        usdt=usdt,
        initial_balance=initial_balance,
        bars_analyzed=len(df5) - WARMUP_BARS,
        signals_generated=signals_generated,
        extra_params={
            "every_n_bars": analyze_every,
            "fee_bps": settings.fees.taker_bps,
            "slippage_bps": SLIPPAGE_BPS,
            "single_position": True,
        },
    )


# ---------------------------------------------------------------------- #
# internals
# ---------------------------------------------------------------------- #

def _slice_frames(
    frames: dict[str, pd.DataFrame],
    rules: dict[str, str],
    t: pd.Timestamp,
    bar_step: pd.Timedelta,
    windows: dict[str, int],
) -> dict[str, pd.DataFrame]:
    """Data visible at decision time t (bar close): higher timeframes only
    include fully completed bars (label + rule <= decision time)."""
    decision = t + bar_step
    out: dict[str, pd.DataFrame] = {}
    for tf, window in windows.items():
        df = frames[tf]
        cutoff = decision if tf == "5m" else decision - pd.to_timedelta(rules[tf])
        out[tf] = df.loc[:cutoff].iloc[-window:]
    return out


def _daily_gate_ok(pnl_today: float, equity: float, max_daily_loss_pct: float) -> bool:
    if pnl_today >= 0 or equity <= 0:
        return True
    return abs(pnl_today) / equity * 100.0 < max_daily_loss_pct


def _drawdown_gate_ok(equity: float, peak: float, max_drawdown_pct: float) -> bool:
    if peak <= 0:
        return True
    return equity >= peak * (1 - max_drawdown_pct / 100.0)


def _close_position(
    position: dict,
    exit_price: float,
    exit_time: pd.Timestamp,
    reason: str,
    trades: list[BacktestTrade],
    usdt: float,
    fee: float,
    slippage: float,
) -> tuple[float, float]:
    """Close a simulated position; returns (new_usdt, realized_pnl)."""
    fill = exit_price * (1.0 - slippage)
    proceeds = position["qty"] * fill
    fee_amount = proceeds * fee
    net = proceeds - fee_amount
    pnl = net - position["quote"]
    usdt = round(usdt + net, 8)
    trades.append(
        BacktestTrade(
            entry_time=position["entry_time"].isoformat(),
            exit_time=exit_time.isoformat(),
            entry_price=position["entry"],
            exit_price=round(fill, 8),
            quantity=round(position["qty"], 8),
            quote_amount=position["quote"],
            pnl=round(pnl, 8),
            pnl_pct=round(pnl / position["quote"] * 100.0, 4),
            reason=reason,
            stop_loss=position["sl"] or 0.0,
            take_profit=position["tp"] or 0.0,
            score=position["score"],
        )
    )
    return usdt, pnl


def _build_report(
    *,
    symbol: str,
    settings: BotSettings,
    df5: pd.DataFrame,
    warmup: int,
    trades: list[BacktestTrade],
    equity_pts: list[tuple[pd.Timestamp, float]],
    usdt: float,
    initial_balance: float,
    bars_analyzed: int,
    signals_generated: int,
    extra_params: dict,
) -> BacktestReport:
    wins = [t for t in trades if t.pnl > 0]
    losses = [t for t in trades if t.pnl <= 0]
    gross_win = sum(t.pnl for t in wins)
    gross_loss = abs(sum(t.pnl for t in losses))

    equities = [e for _, e in equity_pts]
    peak = equities[0]
    max_dd = 0.0
    for e in equities:
        peak = max(peak, e)
        if peak > 0:
            max_dd = max(max_dd, (peak - e) / peak * 100.0)

    returns = pd.Series(equities).pct_change().dropna()
    if len(returns) > 1 and returns.std() > 0:
        sharpe = float(returns.mean() / returns.std() * (BARS_PER_YEAR_5M ** 0.5))
    else:
        sharpe = None

    rr_list = [
        t.pnl / ((t.entry_price - t.stop_loss) * t.quantity)
        for t in trades
        if t.stop_loss and t.entry_price > t.stop_loss and t.quantity > 0
    ]
    avg_rr = round(sum(rr_list) / len(rr_list), 3) if rr_list else None

    window = df5["close"].iloc[warmup:]
    buy_hold = (
        float((window.iloc[-1] - window.iloc[0]) / window.iloc[0] * 100.0)
        if len(window) > 1 and window.iloc[0] > 0
        else 0.0
    )

    return BacktestReport(
        symbol=symbol,
        timeframe="5m",
        period_start=df5.index[warmup].isoformat(),
        period_end=df5.index[-1].isoformat(),
        initial_balance=initial_balance,
        final_equity=round(usdt, 8),
        total_return_pct=round((usdt - initial_balance) / initial_balance * 100.0, 3),
        buy_hold_return_pct=round(buy_hold, 3),
        total_trades=len(trades),
        wins=len(wins),
        losses=len(losses),
        win_rate_pct=round(len(wins) / len(trades) * 100.0, 1) if trades else 0.0,
        profit_factor=round(gross_win / gross_loss, 3) if gross_loss > 0 else None,
        avg_rr=avg_rr,
        max_drawdown_pct=round(max_dd, 3),
        sharpe=round(sharpe, 3) if sharpe is not None else None,
        bars_analyzed=bars_analyzed,
        signals_generated=signals_generated,
        equity_curve=[{"t": t.isoformat(), "v": round(e, 8)} for t, e in equity_pts],
        trades=[asdict(t) for t in trades],
        params={
            "strategy": settings.strategy.name,
            "min_signal_score": settings.strategy.min_signal_score,
            "risk_per_trade_pct": settings.risk.risk_per_trade_pct,
            "min_risk_reward": settings.risk.min_risk_reward,
            **extra_params,
        },
    )
