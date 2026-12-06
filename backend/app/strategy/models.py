"""Strategy data models."""
from __future__ import annotations

import datetime as dt
from typing import Any
from dataclasses import dataclass, field


@dataclass(slots=True)
class TFIndicators:
    """Indicator snapshot for one timeframe."""

    timeframe: str
    close: float
    ema9: float
    ema21: float
    ema50: float
    ema200: float
    rsi14: float
    macd: float
    macd_signal: float
    macd_hist: float
    macd_hist_prev: float
    atr14: float
    bb_upper: float
    bb_middle: float
    bb_lower: float
    vwap: float
    volume: float
    volume_sma20: float


@dataclass(slots=True)
class Signal:
    symbol: str
    direction: str  # LONG / NONE
    score: float  # 0..100
    components: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    entry_price: float = 0.0
    stop_loss: float | None = None
    take_profit: float | None = None
    atr: float = 0.0
    timeframe: str = "5m"
    mode: str = "paper"
    phase: str = "rejected"
    candle_closed_at: dt.datetime | None = None
    expires_at: dt.datetime | None = None
    net_rr: float | None = None
    dip_atr: float | None = None
    strategy_state: dict[str, Any] = field(default_factory=dict)
    created_at: dt.datetime = field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    )

    @property
    def reason_text(self) -> str:
        return "; ".join(self.reasons) if self.reasons else "no conditions met"

    @property
    def risk_reward(self) -> float | None:
        if self.stop_loss is None or self.take_profit is None or self.entry_price <= 0:
            return None
        risk = self.entry_price - self.stop_loss
        reward = self.take_profit - self.entry_price
        if risk <= 0:
            return None
        return round(reward / risk, 3)
