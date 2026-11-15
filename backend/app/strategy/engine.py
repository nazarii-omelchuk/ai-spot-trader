"""Strategy Engine: multi-timeframe analysis and Signal Score (0..100).

Long-only Spot system. Score weights (master prompt section 5):
  trend 25 | momentum 20 | volume 15 | rsi 10 | macd 10 | htf-confirm 20.

A signal is proposed only when all eight master-prompt conditions hold;
anomalies (spikes, unstable 24h moves, extreme RSI) veto the signal outright.
"""
from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from app.market import indicators as ind
from app.market.data import MarketDataService
from app.schemas import BotSettings
from app.strategy.models import Signal, TFIndicators

logger = logging.getLogger(__name__)

# Percent-change window for "24h change" approximation on the 5m frame.
BARS_24H_5M = 288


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
                "5m": await self._market.candles.get(symbol, st.entry_timeframe, limit=500),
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
        tf5 = _analyze_tf("5m", frames["5m"])
        tf15 = _analyze_tf("15m", frames["15m"])
        tf1h = _analyze_tf("1h", frames["1h"])
        tf4h = _analyze_tf("4h", frames["4h"])
    except (KeyError, IndexError, ValueError):
        logger.warning("compute_signal %s: insufficient candle data", symbol)
        return None

    signal = Signal(
        symbol=symbol,
        direction="NONE",
        score=0.0,
        entry_price=tf5.close,
        atr=tf5.atr14,
        timeframe="5m",
        mode=settings.mode,
    )

    # --- Anomaly veto (master prompt: condition 8) ---
    anomalies = _detect_anomalies(frames["5m"], tf5)
    if anomalies:
        signal.reasons.extend(anomalies)
        return signal

    components: dict[str, float] = {}

    # --- Trend (25): 5m alignment + close above EMA50 + 1h alignment ---
    trend = 0.0
    if tf5.ema9 > tf5.ema21 > tf5.ema50:
        trend += 10.0
        signal.reasons.append("5m EMA9>21>50")
    if tf5.close > tf5.ema50:
        trend += 5.0
        signal.reasons.append("5m close>EMA50")
    if tf1h.ema21 > tf1h.ema50 and tf1h.close > tf1h.ema50:
        trend += 10.0
        signal.reasons.append("1h uptrend")
    components["trend"] = trend

    # --- Momentum (20): 15m structure + MACD + VWAP ---
    momentum = 0.0
    if tf15.ema9 > tf15.ema21:
        momentum += 8.0
        signal.reasons.append("15m EMA9>21")
    if tf15.macd_hist > 0:
        momentum += 7.0
        signal.reasons.append("15m MACD hist>0")
    if tf15.close > tf15.vwap:
        momentum += 5.0
        signal.reasons.append("15m close>VWAP")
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
        signal.reasons.append("5m MACD>signal")
    if tf5.macd_hist > tf5.macd_hist_prev > 0:
        macd_score += 5.0
        signal.reasons.append("MACD hist rising")
    components["macd"] = macd_score

    # --- HTF confirmation (20): 1h momentum + 4h regime bullish ---
    htf = 0.0
    if tf1h.ema9 > tf1h.ema21 and tf1h.macd_hist > 0:
        htf += 10.0
        signal.reasons.append("1h momentum up")
    if tf4h.close > tf4h.ema50:
        htf += 10.0
        signal.reasons.append("4h above EMA50")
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
    rr = settings.risk.min_risk_reward
    signal.take_profit = round(
        tf5.close + rr * sl_distance, _price_decimals(tf5.close)
    )
    signal.reasons.append(
        f"LONG score {total:.0f} (SL x1.5ATR, RR 1:{rr:g})"
    )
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


def _detect_anomalies(frame5: pd.DataFrame, tf5: TFIndicators) -> list[str]:
    anomalies: list[str] = []
    last = frame5.iloc[-1]
    candle_range = float(last["high"]) - float(last["low"])
    if tf5.atr14 > 0 and candle_range > 4.0 * tf5.atr14:
        anomalies.append(f"anomaly: candle range {candle_range:.6g} > 4xATR")
    change_24h = ind.price_change_pct(frame5["close"], min(BARS_24H_5M, len(frame5) - 1))
    if change_24h is not None and abs(change_24h) > 15.0:
        anomalies.append(f"anomaly: 24h change {change_24h:+.1f}% unstable")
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
        "atr": signal.atr,
        "timeframe": signal.timeframe,
        "created_at": signal.created_at.isoformat(timespec="seconds"),
    }
