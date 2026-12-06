"""Strategy/risk integration: real rules, deterministic closed candle inputs."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pandas as pd
import pytest
from pydantic import ValidationError

from app.risk.costs import net_risk_reward, proceeds_per_quote
from app.risk.manager import RiskManager
from app.schemas import BotSettings, StrategySettings
from app.strategy.engine import _detect_anomalies, compute_signal
from tests.test_strategy import uptrend_frames


def test_real_momentum_signal_passes_real_cost_aware_risk():
    settings = BotSettings()
    signal = compute_signal("BTCUSDT", uptrend_frames(), settings)
    assert signal.direction == "LONG"
    decision = RiskManager(settings).check_entry(balance_usdt=10000, open_positions=0,
        open_symbols=set(), equity_peak=10000, equity_now=10000, realized_pnl_today=0,
        symbol=signal.symbol, entry_price=signal.entry_price, stop_loss=signal.stop_loss,
        take_profit=signal.take_profit, bot_running=True)
    assert decision.allowed, decision.reason
    assert decision.expected_rr >= settings.risk.min_risk_reward


def test_net_rr_counts_costs_in_loss_and_reward():
    rr = net_risk_reward(100, 95, 110, 10, 5)
    assert rr == pytest.approx((proceeds_per_quote(100, 110, 10, 5) - 1)
                              / (1 - proceeds_per_quote(100, 95, 10, 5)))
    assert rr < 1.94  # the old numerator-only model overstated this value


def test_equity_based_reserve_cannot_be_spent_when_cash_is_allocated():
    rm = RiskManager(BotSettings())
    assert rm.position_size(200, 100, 99, equity_now=1000) == 0
    amount = rm.position_size(250, 100, 99, equity_now=1000)
    assert 0 < amount <= 50
    assert amount * (1 - proceeds_per_quote(100, 99, 10, 5)) <= 7.5


def test_nonfinite_price_is_rejected():
    rm = RiskManager(BotSettings())
    decision = rm.check_entry(balance_usdt=100, open_positions=0, open_symbols=set(),
        equity_peak=100, equity_now=100, realized_pnl_today=0, symbol="BTCUSDT",
        entry_price=float("nan"), stop_loss=95, take_profit=110, bot_running=True)
    assert not decision.allowed


def test_configured_frame_metadata_and_expiry():
    settings = BotSettings()
    settings.strategy.entry_timeframe = "15m"
    frames = uptrend_frames()
    signal = compute_signal("BTCUSDT", frames, settings)
    expected = pd.Timestamp(frames["5m"].index[-1]).tz_localize("UTC") + pd.Timedelta(minutes=15)
    assert signal.timeframe == "15m"
    assert signal.candle_closed_at == expected.to_pydatetime()
    assert signal.expires_at - signal.candle_closed_at == dt.timedelta(minutes=45)


def test_one_minute_short_history_is_not_silently_treated_as_24h():
    frame = uptrend_frames()["5m"]
    tf = SimpleNamespace(atr14=1, rsi14=50, volume=100, volume_sma20=100)
    assert any("unavailable" in reason for reason in _detect_anomalies(frame, tf, "1m"))


def pullback_case(monkeypatch):
    settings = BotSettings(strategy=StrategySettings(name="trend_pullback_v1"))
    frames = uptrend_frames()
    # Sufficient closed HTF regime history; all test prices are synthetic.
    frames["4h"] = pd.concat([frames["4h"]] * 3, ignore_index=True)
    for key, freq in [("5m", "5min"), ("15m", "15min"), ("1h", "1h"), ("4h", "4h")]:
        delta = pd.Timedelta(freq)
        frames[key].index = pd.date_range(end=pd.Timestamp("2026-01-20T12:00:00Z") - delta, periods=len(frames[key]), freq=freq)
    frame = frames["15m"]
    frame.loc[frame.index[-21:], ["open", "high", "low", "close"]] = [100.1, 100.2, 100.0, 100.1]
    frame.loc[frame.index[-21], "high"] = 106.0
    frame.loc[frame.index[-1], ["open", "high", "low", "close"]] = [100.1, 100.5, 100.05, 100.4]
    entry_frame = frames["5m"]
    entry_frame.loc[entry_frame.index[-2:], ["open", "high", "low", "close"]] = [100.1, 100.2, 100.05, 100.1]
    entry_frame.loc[entry_frame.index[-1], ["open", "high", "low", "close"]] = [100.1, 100.5, 100.05, 100.4]
    indicator = SimpleNamespace(close=100.4, ema9=100.2, ema21=99.0, ema50=98.0,
        ema200=97.0, atr14=2.0, rsi14=41.0, volume=100, volume_sma20=100)
    monkeypatch.setattr("app.strategy.engine._analyze_tf", lambda *args: indicator)
    monkeypatch.setattr("app.strategy.engine._detect_anomalies", lambda *args: [])
    rsi = pd.Series(39.0, index=frame.index)
    rsi.iloc[-1] = 41
    monkeypatch.setattr("app.strategy.engine.ind.rsi", lambda *args: rsi)
    return settings, frames, indicator


def test_pullback_requires_regime_dip_recovery_and_confirmation(monkeypatch):
    settings, frames, _ = pullback_case(monkeypatch)
    signal = compute_signal("BTCUSDT", frames, settings)
    assert signal.direction == "LONG", signal.reasons
    assert signal.net_rr >= 2
    assert signal.take_profit == 105.5  # actual preceding resistance minus ATR buffer
    assert signal.strategy_state["dip_low"] == 100
    assert signal.strategy_state["name"] == "trend_pullback_v1"


def test_pullback_bearish_higher_timeframe_is_a_hard_veto(monkeypatch):
    settings, frames, indicator = pullback_case(monkeypatch)
    indicator.ema200 = 101
    signal = compute_signal("BTCUSDT", frames, settings)
    assert signal.direction == "NONE"
    assert "regime" in signal.reason_text


def test_pullback_does_not_stretch_unreachable_resistance_for_rr(monkeypatch):
    settings, frames, indicator = pullback_case(monkeypatch)
    indicator.close = 103
    frames["5m"].iloc[-1, frames["5m"].columns.get_loc("close")] = 103
    signal = compute_signal("BTCUSDT", frames, settings)
    assert signal.direction == "NONE"
    assert signal.take_profit == 105.5
    assert "net RR" in signal.reason_text


def test_pullback_uses_confirm_frame_dip_not_entry_frame_history(monkeypatch):
    settings, frames, _ = pullback_case(monkeypatch)
    baseline = compute_signal("BTCUSDT", frames, settings)
    assert baseline.direction == "LONG"
    frames["15m"].loc[frames["15m"].index[-5], "low"] = 90
    signal = compute_signal("BTCUSDT", frames, settings)
    assert signal.direction == "NONE"
    assert "outside configured range" in signal.reason_text


def test_new_entry_low_invalidates_fixed_confirm_frame_setup(monkeypatch):
    settings, frames, _ = pullback_case(monkeypatch)
    frames["5m"].loc[frames["5m"].index[-1], "low"] = 99.9
    signal = compute_signal("BTCUSDT", frames, settings)
    assert signal.direction == "NONE"
    assert "fixed pullback low" in signal.reason_text


def test_recovered_entry_after_earlier_low_break_does_not_revive_setup(monkeypatch):
    settings, frames, _ = pullback_case(monkeypatch)
    frames["5m"].loc[frames["5m"].index[-2], "low"] = 99.9
    signal = compute_signal("BTCUSDT", frames, settings)
    assert signal.direction == "NONE"
    assert "fixed pullback low" in signal.reason_text


def test_old_recovery_expires_despite_later_entry_candle(monkeypatch):
    settings, frames, _ = pullback_case(monkeypatch)
    frames["5m"].index = frames["5m"].index + pd.Timedelta(minutes=15)
    signal = compute_signal("BTCUSDT", frames, settings)
    assert signal.direction == "NONE"
    assert "expired" in signal.reason_text


def test_invalid_pullback_bounds_are_rejected():
    with pytest.raises(ValidationError):
        StrategySettings(pullback_min_atr=4, pullback_max_atr=2)


def test_pullback_higher_frames_cannot_be_lower_than_entry():
    with pytest.raises(ValidationError):
        StrategySettings(name="trend_pullback_v1", entry_timeframe="1h", confirm_timeframe="15m")


def test_legacy_settings_keep_values_and_gain_additive_defaults():
    original = {"strategy": {"name": "trend_momentum", "min_signal_score": 82},
                "risk": {"max_open_positions": 2}, "fees": {"taker_bps": 8}}
    settings = BotSettings.model_validate(original)
    assert settings.risk.max_open_positions == 2
    assert settings.strategy.min_signal_score == 82
    assert settings.fees.taker_bps == 8
    assert settings.fees.slippage_bps == 5
