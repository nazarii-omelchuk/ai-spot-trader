"""Pydantic schemas for the REST API and persistence defaults."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

Timeframe = Literal["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d"]


# --- Health / system ---
class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    time: str


class BotStateResponse(BaseModel):
    status: str
    mode: str
    emergency_stop: bool
    started_at: str | None = None
    last_sync_at: str | None = None
    last_error: str | None = None
    last_error_at: str | None = None


class SystemStatusResponse(BaseModel):
    app_version: str
    uptime_seconds: float
    database: str
    bot: BotStateResponse
    binance_configured: bool
    binance_online: bool
    paper_mode: bool
    live_trading_enabled: bool


# --- Auth ---
class AuthStatusResponse(BaseModel):
    configured: bool
    authenticated: bool


class SetupRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    token: str
    expires_at: str


class UserResponse(BaseModel):
    username: str
    created_at: str


# --- Bot settings ---
class ModeSwitchRequest(BaseModel):
    """PHASE 7: switch the trading mode.

    ``confirm`` must be the exact phrase CONFIRM_PHRASE ("I UNDERSTAND") on
    BOTH calls of the double-confirmation flow when targeting live mode.
    """

    mode: Literal["paper", "live"]
    confirm: str = Field("", max_length=128)


class ModeSwitchResponse(BaseModel):
    mode: str
    status: Literal["switched", "armed", "unchanged", "confirmation_required"]
    message: str
    confirmation_required: bool = False
    confirm_phrase: str = ""


class RiskSettings(BaseModel):
    """Risk Manager parameters (master prompt section 6)."""

    risk_per_trade_pct: float = Field(0.75, ge=0.1, le=2.0, description="Ризик на угоду, % балансу")
    max_open_positions: int = Field(3, ge=1, le=10)
    max_daily_loss_pct: float = Field(2.0, ge=0.5, le=10.0)
    max_drawdown_pct: float = Field(10.0, ge=1.0, le=50.0)
    min_risk_reward: float = Field(2.0, ge=1.0, le=20.0)
    usdt_reserve_pct: float = Field(20.0, ge=0.0, le=90.0)


class StrategySettings(BaseModel):
    """Strategy Engine / Signal Score parameters (section 5)."""

    name: str = Field("trend_momentum", min_length=1, max_length=64)
    min_signal_score: float = Field(70.0, ge=0.0, le=100.0)
    strong_signal_score: float = Field(80.0, ge=0.0, le=100.0)
    entry_timeframe: Timeframe = "5m"
    confirm_timeframe: Timeframe = "15m"
    trend_timeframe: Timeframe = "1h"
    regime_timeframe: Timeframe = "4h"
    # Experimental pullback parameters; old saved settings inherit these defaults.
    pullback_lookback_bars: int = Field(20, ge=5, le=100)
    pullback_min_atr: float = Field(1.0, ge=0.1, le=10.0)
    pullback_max_atr: float = Field(3.0, ge=0.1, le=15.0)
    pullback_rsi_max: float = Field(40.0, ge=5.0, le=60.0)
    pullback_rsi_recovery: float = Field(40.0, ge=10.0, le=70.0)
    pullback_stop_atr: float = Field(0.5, ge=0.1, le=5.0)
    pullback_target_buffer_atr: float = Field(0.25, ge=0.0, le=3.0)
    signal_expiry_bars: int = Field(3, ge=1, le=20)
    reentry_cooldown_bars: int = Field(3, ge=0, le=100)
    max_holding_bars: int = Field(24, ge=1, le=500)
    max_entry_chase_atr: float = Field(0.5, ge=0.0, le=3.0)
    max_spread_bps: float = Field(20.0, ge=0.1, le=200.0)
    break_even_trigger_rr: float = Field(1.0, ge=0.25, le=10.0)
    trailing_start_rr: float = Field(1.5, ge=0.25, le=20.0)
    trailing_distance_atr: float = Field(1.0, ge=0.1, le=10.0)

    @model_validator(mode="after")
    def coherent_pullback_settings(self):
        if self.pullback_max_atr < self.pullback_min_atr:
            raise ValueError("pullback_max_atr must be >= pullback_min_atr")
        if self.pullback_rsi_recovery < self.pullback_rsi_max:
            raise ValueError("pullback_rsi_recovery must be >= pullback_rsi_max")
        if self.trailing_start_rr < self.break_even_trigger_rr:
            raise ValueError("trailing_start_rr must be >= break_even_trigger_rr")
        if self.name == "trend_pullback_v1":
            def seconds(value: str) -> int:
                return int(value[:-1]) * {"m": 60, "h": 3600, "d": 86400}[value[-1]]
            frames = [seconds(value) for value in (self.entry_timeframe, self.confirm_timeframe,
                       self.trend_timeframe, self.regime_timeframe)]
            if not all(left < right for left, right in zip(frames, frames[1:])):
                raise ValueError("Pullback timeframes must satisfy entry < confirmation < trend < regime")
        return self


class ScannerSettings(BaseModel):
    quote_asset: str = Field("USDT", min_length=2, max_length=10)
    min_quote_volume_24h: float = Field(5_000_000.0, ge=0.0)
    max_watchlist: int = Field(50, ge=1, le=200)


class FeeSettings(BaseModel):
    """Binance spot fee assumption used by risk/expected-value math (bps)."""

    maker_bps: float = Field(10.0, ge=0.0, le=100.0)
    taker_bps: float = Field(10.0, ge=0.0, le=100.0)
    slippage_bps: float = Field(5.0, ge=0.0, le=100.0)


class BotSettings(BaseModel):
    mode: Literal["paper", "live"] = "paper"
    risk: RiskSettings = RiskSettings()
    strategy: StrategySettings = StrategySettings()
    scanner: ScannerSettings = ScannerSettings()
    fees: FeeSettings = FeeSettings()


class BotSettingsResponse(BotSettings):
    updated_at: str | None = None
