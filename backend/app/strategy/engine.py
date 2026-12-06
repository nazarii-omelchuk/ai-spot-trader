"""Strategy Engine: multi-timeframe analysis and Signal Score (0..100).

Long-only Spot system. Score weights (master prompt section 5):
  trend 25 | momentum 20 | volume 15 | rsi 10 | macd 10 | htf-confirm 20.

Momentum uses a weighted score with trend, momentum and RSI gates. Pullback
uses mandatory higher-timeframe regime, dip, recovery and confirmation gates.
Anomalies (spikes, unstable 24h moves, extreme RSI) veto either strategy.
"""
from __future__ import annotations

import logging
import datetime as dt
import math
from typing import Any

import pandas as pd

from app.market import indicators as ind
from app.market.data import MarketDataService
from app.schemas import BotSettings
from app.strategy.models import Signal, TFIndicators
from app.risk.costs import net_risk_reward, target_for_net_rr

logger = logging.getLogger(__name__)

def timeframe_seconds(timeframe: str) -> int:
    unit = {"m": 60, "h": 3600, "d": 86400}
    return int(timeframe[:-1]) * unit[timeframe[-1]]


class StrategyEngine:
    def __init__(self, market_data: MarketDataService, bot_settings: BotSettings) -> None:
        self._market = market_data
        self._settings = bot_settings

    def update_settings(self, bot_settings: BotSettings) -> None:
        self._settings = bot_settings

    async def analyze_symbol(self, symbol: str) -> Signal | None:
        """Fetch candle frames for all timeframes and build a signal."""
        st = self._settings.strategy
        try:
            frames = {
                "5m": await self._market.candles.get(symbol, st.entry_timeframe,
                    limit=max(500, math.ceil(86400 / timeframe_seconds(st.entry_timeframe)) + 1)),
                "15m": await self._market.candles.get(symbol, st.confirm_timeframe, limit=300),
                "1h": await self._market.candles.get(symbol, st.trend_timeframe, limit=300),
                "4h": await self._market.candles.get(symbol, st.regime_timeframe, limit=250),
            }
        except Exception as exc:  # noqa: BLE001 — data fetch failures must not kill the loop
            logger.warning("analyze_symbol %s: data unavailable (%s)", symbol, exc)
            return None

        return compute_signal(symbol, frames, self._settings)


def compute_signal(
    symbol: str,
    frames: dict[str, pd.DataFrame],
    settings: BotSettings,
) -> Signal | None:
    """Pure multi-timeframe scoring — testable without network."""
    try:
        tf5 = _analyze_tf(settings.strategy.entry_timeframe, frames["5m"])
        tf15 = _analyze_tf(settings.strategy.confirm_timeframe, frames["15m"])
        tf1h = _analyze_tf(settings.strategy.trend_timeframe, frames["1h"])
        tf4h = _analyze_tf(settings.strategy.regime_timeframe, frames["4h"])
    except (KeyError, IndexError, ValueError):
        logger.warning("compute_signal %s: insufficient candle data", symbol)
        return None

    signal = Signal(
        symbol=symbol,
        direction="NONE",
        score=0.0,
        entry_price=tf5.close,
        atr=tf5.atr14,
        timeframe=settings.strategy.entry_timeframe,
        mode=settings.mode,
    )
    _stamp_signal(signal, frames["5m"], settings)

    if settings.strategy.name not in {"trend_momentum", "trend_pullback_v1"}:
        signal.reasons.append(f"unsupported strategy: {settings.strategy.name}")
        return signal

    # --- Anomaly veto (master prompt: condition 8) ---
    anomalies = _detect_anomalies(frames["5m"], tf5, settings.strategy.entry_timeframe)
    if anomalies:
        signal.reasons.extend(anomalies)
        return signal

    if settings.strategy.name == "trend_pullback_v1":
        return _compute_pullback(signal, frames, tf5, tf15, tf1h, tf4h, settings)

    components: dict[str, float] = {}

    # --- Trend (25): 5m alignment + close above EMA50 + 1h alignment ---
    trend = 0.0
    if tf5.ema9 > tf5.ema21 > tf5.ema50:
        trend += 10.0
        signal.reasons.append(f"{tf5.timeframe} EMA9>21>50")
    if tf5.close > tf5.ema50:
        trend += 5.0
        signal.reasons.append(f"{tf5.timeframe} close>EMA50")
    if tf1h.ema21 > tf1h.ema50 and tf1h.close > tf1h.ema50:
        trend += 10.0
        signal.reasons.append(f"{tf1h.timeframe} uptrend")
    components["trend"] = trend

    # --- Momentum (20): 15m structure + MACD + VWAP ---
    momentum = 0.0
    if tf15.ema9 > tf15.ema21:
        momentum += 8.0
        signal.reasons.append(f"{tf15.timeframe} EMA9>21")
    if tf15.macd_hist > 0:
        momentum += 7.0
        signal.reasons.append(f"{tf15.timeframe} MACD hist>0")
    if tf15.close > tf15.vwap:
        momentum += 5.0
        signal.reasons.append(f"{tf15.timeframe} close>VWAP")
    components["momentum"] = momentum

    # --- Volume (15): participation relative to 5m volume SMA ---
    ratio = tf5.volume / tf5.volume_sma20 if tf5.volume_sma20 > 0 else 0.0
    if ratio >= 1.5:
        components["volume"] = 15.0
        signal.reasons.append(f"volume x{ratio:.2f}")
    elif ratio >= 1.2:
        components["volume"] = 10.0
        signal.reasons.append(f"volume x{ratio:.2f}")
    elif ratio >= 0.9:
        components["volume"] = 5.0
    else:
        components["volume"] = 0.0

    # --- RSI (10): momentum present but not overbought ---
    rsi = tf5.rsi14
    if 50.0 <= rsi < 70.0:
        components["rsi"] = 10.0
        signal.reasons.append(f"RSI {rsi:.0f}")
    elif 40.0 <= rsi < 50.0:
        components["rsi"] = 5.0
    else:
        components["rsi"] = 0.0

    # --- MACD (10): 5m cross above signal + histogram rising ---
    macd_score = 0.0
    if tf5.macd > tf5.macd_signal:
        macd_score += 5.0
        signal.reasons.append(f"{tf5.timeframe} MACD>signal")
    if tf5.macd_hist > tf5.macd_hist_prev > 0:
        macd_score += 5.0
        signal.reasons.append("MACD hist rising")
    components["macd"] = macd_score

    # --- HTF confirmation (20): 1h momentum + 4h regime bullish ---
    htf = 0.0
    if tf1h.ema9 > tf1h.ema21 and tf1h.macd_hist > 0:
        htf += 10.0
        signal.reasons.append(f"{tf1h.timeframe} momentum up")
    if tf4h.close > tf4h.ema50:
        htf += 10.0
        signal.reasons.append(f"{tf4h.timeframe} above EMA50")
    components["htf"] = htf

    total = sum(components.values())
    signal.components = components
    signal.score = round(total, 1)

    # --- Master prompt conditions 1-3 (trend, momentum, RSI not overbought) ---
    if trend < 15.0 or momentum < 10.0:
        signal.reasons.append("trend/momentum not confirmed")
        return signal
    if rsi >= 70.0:
        signal.reasons.append("RSI overbought")
        return signal

    min_score = settings.strategy.min_signal_score
    if total < min_score:
        signal.reasons.append(f"score {total:.0f} < {min_score:.0f}")
        return signal

    # --- ATR-based SL/TP (condition 6/7) ---
    if tf5.atr14 <= 0:
        signal.reasons.append("ATR unavailable")
        return signal
    sl_distance = 1.5 * tf5.atr14
    signal.direction = "LONG"
    signal.stop_loss = round(tf5.close - sl_distance, _price_decimals(tf5.close))
    if not 0 < signal.stop_loss < tf5.close:
        signal.direction = "NONE"
        signal.reasons.append("ATR stop does not bracket a positive entry")
        return signal
    rr = settings.risk.min_risk_reward
    # The threshold is NET RR. A gross target of rr * ATR can never pass the
    # same threshold after costs; derive a compatible target and round up.
    decimals = _price_decimals(tf5.close)
    target = target_for_net_rr(tf5.close, signal.stop_loss, rr,
                              settings.fees.taker_bps, settings.fees.slippage_bps)
    signal.take_profit = math.ceil(target * 10 ** decimals) / 10 ** decimals
    signal.net_rr = net_risk_reward(tf5.close, signal.stop_loss, signal.take_profit,
                                   settings.fees.taker_bps, settings.fees.slippage_bps)
    signal.phase = "ready"
    signal.strategy_state["initial_stop_loss"] = signal.stop_loss
    signal.reasons.append(
        f"LONG score {total:.0f} (SL x1.5ATR, net RR 1:{signal.net_rr:.2f})"
    )
    return signal


def _stamp_signal(signal: Signal, frame: pd.DataFrame, settings: BotSettings) -> None:
    st = settings.strategy
    opened = pd.Timestamp(frame.index[-1])
    opened = opened.tz_localize("UTC") if opened.tzinfo is None else opened.tz_convert("UTC")
    closed = (opened + pd.Timedelta(seconds=timeframe_seconds(st.entry_timeframe))).to_pydatetime()
    signal.candle_closed_at = closed
    signal.created_at = closed.replace(tzinfo=None)
    signal.expires_at = closed + dt.timedelta(seconds=timeframe_seconds(st.entry_timeframe) * st.signal_expiry_bars)
    signal.strategy_state = {
        "name": st.name, "signal_candle_closed_at": closed.isoformat(),
        "expires_at": signal.expires_at.isoformat(), "max_holding_bars": st.max_holding_bars,
        "entry_timeframe": st.entry_timeframe, "confirm_timeframe": st.confirm_timeframe,
        "atr": signal.atr, "high_watermark": signal.entry_price,
        "break_even_trigger_rr": st.break_even_trigger_rr,
        "trailing_start_rr": st.trailing_start_rr, "trailing_distance_atr": st.trailing_distance_atr,
        "reentry_cooldown_bars": st.reentry_cooldown_bars,
        "fee_bps": settings.fees.taker_bps, "slippage_bps": settings.fees.slippage_bps,
    }


def _compute_pullback(signal: Signal, frames: dict[str, pd.DataFrame], entry: TFIndicators,
                      confirmation: TFIndicators, trend: TFIndicators, regime: TFIndicators,
                      settings: BotSettings) -> Signal:
    """Buy a confirmed recovery within a bullish higher-timeframe regime.

    Resistance is observed BEFORE the dip; it is never stretched to manufacture
    an acceptable RR. All frames supplied by live/backtest adapters are closed.
    """
    st = settings.strategy
    frame = frames["15m"]
    entry_frame = frames["5m"]
    if len(frames["1h"]) < 200 or len(frames["4h"]) < 200:
        signal.reasons.append("regime requires 200 closed higher-timeframe candles")
        return signal
    trend_slope = ind.ema(frames["1h"]["close"], 50)
    regime_slope = ind.ema(frames["4h"]["close"], 50)
    if not (trend.close > trend.ema50 and trend.ema21 > trend.ema50 > trend.ema200
            and regime.close > regime.ema50 > regime.ema200
            and float(trend_slope.iloc[-1]) > float(trend_slope.iloc[-4])
            and float(regime_slope.iloc[-1]) > float(regime_slope.iloc[-4])):
        signal.reasons.append("higher-timeframe bullish regime not confirmed")
        return signal
    signal.components["regime"] = 25.0
    signal.score = 25.0
    if confirmation.atr14 <= 0 or len(frame) < st.pullback_lookback_bars + 2:
        signal.reasons.append("insufficient pullback history or ATR")
        return signal
    window = frame.iloc[-st.pullback_lookback_bars - 1:-1]
    high_position = int(window["high"].to_numpy().argmax())
    after_peak = window.iloc[high_position + 1:]
    if after_peak.empty:
        signal.reasons.append("waiting for a dip after the prior swing high")
        return signal
    resistance = float(window["high"].iloc[high_position])
    dip_low = float(after_peak["low"].min())
    signal.atr = confirmation.atr14
    signal.strategy_state["atr"] = confirmation.atr14
    signal.dip_atr = (resistance - dip_low) / confirmation.atr14
    signal.strategy_state.update(dip_low=dip_low, resistance=resistance)
    if not st.pullback_min_atr <= signal.dip_atr <= st.pullback_max_atr:
        signal.reasons.append(f"dip {signal.dip_atr:.2f} ATR outside configured range")
        return signal
    signal.components["dip"] = 25.0
    signal.score = 50.0
    signal.phase = "watching"
    rsi = ind.rsi(frame["close"], 14)
    dip_rsi = rsi.reindex(after_peak.index)
    previous_rsi, current_rsi = float(rsi.iloc[-2]), float(rsi.iloc[-1])
    if not (float(dip_rsi.min()) <= st.pullback_rsi_max
            and previous_rsi < st.pullback_rsi_recovery <= current_rsi):
        signal.reasons.append("waiting for RSI recovery across configured threshold")
        return signal
    signal.components["recovery"] = 25.0
    signal.score = 75.0
    confirmation_open = pd.Timestamp(frame.index[-1])
    confirmation_open = confirmation_open.tz_localize("UTC") if confirmation_open.tzinfo is None else confirmation_open.tz_convert("UTC")
    recovery_at = (confirmation_open + pd.Timedelta(seconds=timeframe_seconds(st.confirm_timeframe))).to_pydatetime()
    signal.expires_at = recovery_at + dt.timedelta(seconds=timeframe_seconds(st.entry_timeframe) * st.signal_expiry_bars)
    signal.strategy_state.update(recovery_candle_closed_at=recovery_at.isoformat(),
                                 expires_at=signal.expires_at.isoformat())
    if signal.candle_closed_at < recovery_at or signal.candle_closed_at >= signal.expires_at:
        signal.phase = "rejected"
        signal.reasons.append("higher-timeframe recovery is not current or setup expired")
        return signal
    candle = entry_frame.iloc[-1]
    # A later bounce cannot revive a setup whose fixed low was already broken
    # during its recovery/entry window.
    entry_opens = pd.to_datetime(entry_frame.index, utc=True)
    since_recovery = entry_frame.loc[entry_opens >= confirmation_open]
    if since_recovery.empty or float(since_recovery["low"].min()) < dip_low:
        signal.phase = "rejected"
        signal.reasons.append("entry candle broke the fixed pullback low")
        return signal
    if not (entry.close > float(entry_frame["high"].iloc[-2])
            and entry.close > float(candle["open"]) and entry.close > entry.ema9):
        signal.reasons.append(f"waiting for {st.entry_timeframe} bullish close above previous high and EMA9")
        return signal
    signal.components["confirmation"] = 25.0
    signal.score = 100.0
    decimals = _price_decimals(entry.close)
    signal.stop_loss = math.floor((dip_low - st.pullback_stop_atr * confirmation.atr14) * 10 ** decimals) / 10 ** decimals
    signal.take_profit = math.floor((resistance - st.pullback_target_buffer_atr * confirmation.atr14) * 10 ** decimals) / 10 ** decimals
    signal.net_rr = net_risk_reward(entry.close, signal.stop_loss, signal.take_profit,
                                   settings.fees.taker_bps, settings.fees.slippage_bps)
    if signal.net_rr is None or signal.net_rr < settings.risk.min_risk_reward:
        signal.phase = "rejected"
        signal.reasons.append(f"prior resistance leaves insufficient net RR ({signal.net_rr})")
        return signal
    signal.direction = "LONG"
    signal.phase = "ready"
    signal.strategy_state["initial_stop_loss"] = signal.stop_loss
    signal.reasons.append(f"pullback {signal.dip_atr:.2f} ATR; RSI recovered; confirmed rebound; net RR {signal.net_rr:.2f}")
    return signal


def _analyze_tf(timeframe: str, frame: pd.DataFrame) -> TFIndicators:
    if len(frame) < 210:
        # EMA200 needs enough history; 4h frames may be shorter on new pairs.
        if len(frame) < 50:
            raise ValueError(f"{timeframe}: too few candles ({len(frame)})")
    close = frame["close"]
    high = frame["high"]
    low = frame["low"]
    volume = frame["volume"]

    ema200_val = float(ind.ema(close, 200).iloc[-1]) if len(frame) >= 200 else float(ind.ema(close, min(50, len(frame))).iloc[-1])
    macd_df = ind.macd(close)
    bb = ind.bollinger(close)
    vw = ind.vwap(frame)

    return TFIndicators(
        timeframe=timeframe,
        close=float(close.iloc[-1]),
        ema9=float(ind.ema(close, 9).iloc[-1]),
        ema21=float(ind.ema(close, 21).iloc[-1]),
        ema50=float(ind.ema(close, 50).iloc[-1]),
        ema200=ema200_val,
        rsi14=float(ind.rsi(close, 14).iloc[-1]),
        macd=float(macd_df["macd"].iloc[-1]),
        macd_signal=float(macd_df["signal"].iloc[-1]),
        macd_hist=float(macd_df["histogram"].iloc[-1]),
        macd_hist_prev=float(macd_df["histogram"].iloc[-2]),
        atr14=float(ind.atr(high, low, close, 14).iloc[-1]),
        bb_upper=float(bb["upper"].iloc[-1]),
        bb_middle=float(bb["middle"].iloc[-1]),
        bb_lower=float(bb["lower"].iloc[-1]),
        vwap=float(vw.iloc[-1]) if not pd.isna(vw.iloc[-1]) else float(close.iloc[-1]),
        volume=float(volume.iloc[-1]),
        volume_sma20=float(ind.volume_sma(volume, 20).iloc[-1]),
    )


def _detect_anomalies(frame5: pd.DataFrame, tf5: TFIndicators, timeframe: str = "5m") -> list[str]:
    anomalies: list[str] = []
    last = frame5.iloc[-1]
    candle_range = float(last["high"]) - float(last["low"])
    if tf5.atr14 > 0 and candle_range > 4.0 * tf5.atr14:
        anomalies.append(f"anomaly: candle range {candle_range:.6g} > 4xATR")
    bars_24h = max(1, math.ceil(86400 / timeframe_seconds(timeframe)))
    if len(frame5) <= bars_24h:
        anomalies.append("24h change unavailable: insufficient closed candle history")
        return anomalies
    available_bars = min(bars_24h, len(frame5) - 1)
    horizon_hours = available_bars * timeframe_seconds(timeframe) / 3600
    change_24h = ind.price_change_pct(frame5["close"], available_bars)
    if change_24h is not None and abs(change_24h) > 15.0:
        anomalies.append(f"anomaly: {horizon_hours:g}h change {change_24h:+.1f}% unstable")
    if tf5.rsi14 > 90.0 or (tf5.rsi14 == 100.0 and tf5.volume > 5.0 * tf5.volume_sma20):
        anomalies.append(f"anomaly: extreme RSI {tf5.rsi14:.0f}")
    if tf5.volume_sma20 > 0 and tf5.volume > 10.0 * tf5.volume_sma20:
        anomalies.append("anomaly: volume spike >10x SMA20")
    return anomalies


def _price_decimals(price: float) -> int:
    if price >= 1000:
        return 2
    if price >= 1:
        return 4
    return 8


def signal_to_dict(signal: Signal) -> dict[str, Any]:
    return {
        "symbol": signal.symbol,
        "direction": signal.direction,
        "score": signal.score,
        "components": signal.components,
        "reasons": signal.reasons,
        "reason_text": signal.reason_text,
        "entry_price": signal.entry_price,
        "stop_loss": signal.stop_loss,
        "take_profit": signal.take_profit,
        "risk_reward": signal.risk_reward,
        "net_rr": signal.net_rr,
        "phase": signal.phase,
        "strategy": signal.strategy_state.get("name"),
        "dip_atr": signal.dip_atr,
        "candle_time": signal.candle_closed_at.isoformat() if signal.candle_closed_at else None,
        "expires_at": signal.expires_at.isoformat() if signal.expires_at else None,
        "strategy_state": signal.strategy_state,
        "atr": signal.atr,
        "timeframe": signal.timeframe,
        "created_at": signal.created_at.isoformat(timespec="seconds"),
    }
