"""Replay causality, execution costs and independent metric regressions."""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.backtest import engine
from app.schemas import BotSettings


def config():
    settings = BotSettings()
    for field in ("entry_timeframe", "confirm_timeframe", "trend_timeframe", "regime_timeframe"):
        setattr(settings.strategy, field, "5m")
    settings.risk.min_risk_reward = 1
    return settings


def candles(n=340):
    return pd.DataFrame({"open": 100., "high": 100.1, "low": 99.9, "close": 100., "volume": 1000.},
                        index=pd.date_range("2026-01-01", periods=n, freq="5min", tz="UTC"))


def signal(**updates):
    values = dict(direction="LONG", score=100., entry_price=100., stop_loss=95.,
                  take_profit=115., atr=0., expires_at=None, strategy_state={})
    return SimpleNamespace(**{**values, **updates})


def one_signal(monkeypatch, value=None):
    calls = []
    def compute(_symbol, frames, _settings):
        calls.append(frames)
        return (value or signal()) if len(calls) == 1 else None
    monkeypatch.setattr(engine, "compute_signal", compute)
    return calls


def replay(frame, settings=None, **kwargs):
    return engine.run_backtest("TESTUSDT", frame, settings or config(),
                               evaluation_start=frame.index[300],
                               evaluation_end=frame.index[-1] + pd.Timedelta("5min"), **kwargs)


def test_base_slice_excludes_the_candle_opening_at_decision():
    frame = candles(3)
    frame.iloc[1, frame.columns.get_loc("close")] = 999
    result = engine._slice_frames({"5m": frame}, {}, frame.index[0], pd.Timedelta("5min"), {"5m": 500})
    assert len(result["5m"]) == 1
    assert result["5m"].iloc[-1]["close"] == 100


def test_partial_higher_timeframe_and_future_ohlcv_are_invisible():
    source = candles(300)
    t = source.index[120]  # 10:00 base candle, decision at 10:05 UTC
    decision = t + pd.Timedelta("5min")
    rules = {"5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h"}
    windows = {key: 500 for key in rules}
    def visible(data):
        frames = {key: engine.resample_ohlcv(data, rule) for key, rule in rules.items()}
        return engine._slice_frames(frames, rules, t, pd.Timedelta("5min"), windows)
    baseline = visible(source)
    changed = source.copy()
    changed.loc[decision:, ["open", "high", "low", "close", "volume"]] *= 3
    mutated = visible(changed)
    prefix = visible(source.loc[:t])
    for key, rule in rules.items():
        assert baseline[key].index[-1] + pd.Timedelta(rule) <= decision
        pd.testing.assert_frame_equal(baseline[key], mutated[key])
        pd.testing.assert_frame_equal(baseline[key], prefix[key])
    assert baseline["4h"].index[-1].hour == 4  # 08:00..12:00 is still incomplete


def test_future_mutation_and_prefix_extension_cannot_change_past_decisions(monkeypatch):
    frame = candles()
    cutoff = frame.index[325]
    def inspect(data):
        seen = []
        def compute(_symbol, frames, _settings):
            seen.append((frames["5m"].index[-1], tuple(float(f.iloc[-1]["close"]) for f in frames.values())))
            return None
        monkeypatch.setattr(engine, "compute_signal", compute)
        replay(data)
        return [item for item in seen if item[0] < cutoff - pd.Timedelta("5min")]
    original = inspect(frame)
    changed = frame.copy()
    changed.loc[cutoff:, ["open", "high", "low", "close"]] *= 2
    assert inspect(changed) == original
    assert inspect(frame.iloc[:325]) == original
    assert original


def test_round_trip_matches_two_sided_paper_fee_math(monkeypatch):
    one_signal(monkeypatch)
    report = replay(candles())
    trade = report.trades[0]
    fee, slip = .001, .0005
    expected_qty = trade["quote_amount"] / (100 * (1 + slip)) * (1 - fee)
    expected_pnl = expected_qty * 100 * (1 - slip) * (1 - fee) - trade["quote_amount"]
    assert trade["quantity"] == pytest.approx(expected_qty)
    assert trade["pnl"] == pytest.approx(expected_pnl)
    assert trade["fees_paid"] > trade["quote_amount"] * fee
    assert report.final_equity == pytest.approx(100 + expected_pnl, abs=1e-8)


def test_known_opening_gap_take_profit_precedes_later_low(monkeypatch):
    one_signal(monkeypatch, signal(take_profit=110.))
    frame = candles()
    frame.loc[frame.index[301], ["open", "high", "low", "close"]] = [115., 116., 94., 100.]
    trade = replay(frame).trades[0]
    assert trade["reason"] == "take profit"
    assert trade["exit_price"] == pytest.approx(115 * .9995)
    assert pd.Timestamp(trade["exit_time"]) == frame.index[301]


def test_ambiguous_intrabar_collision_is_stop_first(monkeypatch):
    one_signal(monkeypatch, signal(take_profit=110.))
    frame = candles()
    frame.loc[frame.index[301], ["high", "low"]] = [111., 94.]
    trade = replay(frame).trades[0]
    assert trade["reason"] == "stop loss"
    assert trade["exit_price"] == pytest.approx(95 * .9995)


@pytest.mark.parametrize("kind", ["expired", "dip", "chase", "bracket"])
def test_revalidates_entry_at_actual_execution_time(monkeypatch, kind):
    frame = candles()
    proposed = signal()
    if kind == "expired":
        proposed.expires_at = frame.index[300].to_pydatetime()
    elif kind == "dip":
        proposed.strategy_state = {"dip_low": 100.}
    elif kind == "chase":
        proposed.atr = 1.
        proposed.entry_price = 99.
    else:
        frame.loc[frame.index[300], ["open", "high", "low", "close"]] = [120., 121., 119., 120.]
    one_signal(monkeypatch, proposed)
    report = replay(frame)
    assert report.total_trades == 0
    assert report.params["rejected_entries"] == 1


def test_full_risk_gate_rejects_insufficient_net_rr(monkeypatch):
    settings = config()
    settings.risk.min_risk_reward = 2
    one_signal(monkeypatch, signal(stop_loss=98., take_profit=104.))
    report = replay(candles(), settings)
    assert report.total_trades == 0
    assert report.params["rejected_entries"] == 1


def test_actual_fill_filter_rejection_does_not_abort_replay(monkeypatch):
    from app.exchange.filters import FilterError, parse_symbol_info
    info = parse_symbol_info({"symbol": "TESTUSDT", "status": "TRADING", "baseAsset": "TEST", "quoteAsset": "USDT", "filters": []})
    one_signal(monkeypatch)
    monkeypatch.setattr(engine, "validate_and_round_quantity", lambda *_: (_ for _ in ()).throw(FilterError("actual fill below lot minimum")))
    report = replay(candles(), symbol_info=info)
    assert report.total_trades == 0
    assert report.params["rejected_entries"] == 1


def test_holding_timeout_is_anchored_to_actual_fill(monkeypatch):
    one_signal(monkeypatch, signal(strategy_state={"max_holding_bars": 2, "confirm_timeframe": "5m"}))
    frame = candles()
    trade = replay(frame).trades[0]
    assert trade["reason"] == "holding timeout"
    assert pd.Timestamp(trade["exit_time"]) - pd.Timestamp(trade["entry_time"]) == pd.Timedelta("10min")


def test_resample_discards_partial_initial_and_final_buckets():
    frame = candles(8).iloc[1:]
    result = engine.resample_ohlcv(frame, "15min")
    assert list(result.index) == [frame.index[2]]  # only 00:15..00:30 is complete


def test_metrics_use_full_equity_and_original_risk_before_downsampling():
    frame = candles(1200)
    values = np.full(1201, 100.)
    values[117] = 120.
    values[118] = 90.
    values[-1] = 110.
    times = pd.date_range(frame.index[0], periods=1201, freq="5min")
    trade = engine.BacktestTrade("", "", 100., 110., 1., 100., 10., 10., "trailing stop", 105., 120., 100., initial_stop_loss=95., initial_risk_amount=5.)
    report = engine._build_report(symbol="TESTUSDT", settings=config(), df5=frame, warmup=0,
                                 trades=[trade], equity_pts=list(zip(times, values)), usdt=110.,
                                 initial_balance=100., bars_analyzed=1200, signals_generated=1, extra_params={})
    returns = pd.Series(values).pct_change().dropna()
    expected_sharpe = returns.mean() / returns.std() * np.sqrt(365 * 288)
    assert report.max_drawdown_pct == 25
    assert report.avg_rr == 2
    assert report.sharpe == pytest.approx(expected_sharpe, abs=1e-6)
    assert len(report.equity_curve) <= 500


def test_requested_period_and_reproducibility_metadata(monkeypatch):
    monkeypatch.setattr(engine, "compute_signal", lambda *_: None)
    frame = candles(588)
    report = replay(frame)
    assert report.bars_analyzed == 288
    assert pd.Timestamp(report.period_end) - pd.Timestamp(report.period_start) == pd.Timedelta(days=1)
    assert report.params["warmup_bars"] == 300
    assert report.params["settings"] == config().model_dump(mode="json")
    assert len(report.params["data_sha256"]) == 64
    assert report.params["engine_version"] == "causal_ohlcv_v2"


def test_execution_base_supports_one_and_three_minute_timeframes():
    settings = config()
    assert engine.execution_interval(settings) == "5m"
    settings.strategy.entry_timeframe = "3m"
    assert engine.execution_interval(settings) == "1m"
    settings.strategy.entry_timeframe = "5m"
    settings.strategy.confirm_timeframe = "1m"
    assert engine.execution_interval(settings) == "1m"


def test_explicit_evaluation_end_cannot_be_silently_shortened():
    source = candles()
    with pytest.raises(ValueError, match="evaluation end"):
        engine.run_backtest("TESTUSDT", source, config(), evaluation_start=source.index[300],
                            evaluation_end=source.index[-1] + pd.Timedelta("10min"))


async def test_backtest_round_trip_matches_real_paper_engine(monkeypatch):
    from app.database import SessionLocal
    from app.portfolio.manager import PaperPortfolioState, load_paper_state, save_paper_state
    from app.trading.paper import PaperEngine

    one_signal(monkeypatch)
    report = replay(candles())
    trade = report.trades[0]
    async with SessionLocal() as db:
        await save_paper_state(db, PaperPortfolioState(usdt=100., initial=100.))
        paper = PaperEngine(fee_bps=10, slippage_bps=5)
        position = await paper.open_long(db, symbol="TESTUSDT", quote_amount=trade["quote_amount"],
                                         market_price=100., stop_loss=95., take_profit=115., symbol_info=None)
        assert position.quantity == pytest.approx(trade["quantity"], abs=1e-10)
        closed = await paper.close_position(db, position, market_price=100.)
        balance = await load_paper_state(db)
        assert closed.pnl == pytest.approx(trade["pnl"], abs=1e-8)
        assert closed.fees_paid == pytest.approx(trade["fees_paid"], abs=1e-8)
        assert balance.usdt == report.final_equity
