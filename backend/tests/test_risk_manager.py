"""Risk Manager unit tests — the safety-critical gates."""
from __future__ import annotations

import pytest

from app.exchange.filters import parse_symbol_info
from app.risk.manager import RiskManager
from app.schemas import BotSettings


def make_risk(**overrides) -> RiskManager:
    settings = BotSettings()
    for key, value in overrides.items():
        section, field = key.split("__")
        getattr(settings, section).__setattr__(field, value)
    return RiskManager(settings)


def sample_symbol_info() -> object:
    return parse_symbol_info({
        "symbol": "BTCUSDT",
        "status": "TRADING",
        "baseAsset": "BTC",
        "quoteAsset": "USDT",
        "filters": [
            {"filterType": "PRICE_FILTER", "tickSize": "0.01000000"},
            {"filterType": "LOT_SIZE", "minQty": "0.00001000", "maxQty": "9000", "stepSize": "0.00001000"},
            {"filterType": "NOTIONAL", "minNotional": "5.00000000"},
        ],
    })


class TestPositionSizing:
    def test_basic_math(self):
        rm = make_risk()
        # The risk budget includes both adverse fills and both trading fees.
        quote = rm.position_size(100.0, entry_price=100.0, stop_loss_price=98.0)
        from app.risk.costs import proceeds_per_quote
        loss = quote * (1 - proceeds_per_quote(100, 98, 10, 5))
        assert loss == pytest.approx(0.75, abs=1e-8)
        assert quote < 37.5

    def test_reserve_cap(self):
        rm = make_risk(risk__risk_per_trade_pct=1.0, risk__usdt_reserve_pct=20.0)
        # risk 1% of 100 = 1; SL 0.1% away => 1000 -> capped by tradeable 80
        quote = rm.position_size(100.0, entry_price=100.0, stop_loss_price=99.9)
        assert quote == pytest.approx(80.0, abs=0.01)

    def test_invalid_inputs_zero(self):
        rm = make_risk()
        assert rm.position_size(0, 100, 90) == 0
        assert rm.position_size(100, 0, 90) == 0
        assert rm.position_size(100, 100, 100) == 0


class TestExpectedRR:
    def test_fees_reduce_rr(self):
        rm = make_risk()
        # raw RR = 2.0; round-trip fees+slippage shave the reward: 2.0 -> 1.94
        rr = rm.expected_rr_after_fees(entry_price=100.0, take_profit=110.0, stop_loss=95.0)
        assert rr is not None and 0 < rr < 2.0

    def test_zero_risk_none(self):
        rm = make_risk()
        assert rm.expected_rr_after_fees(100.0, 110.0, 100.0) is None


class TestEntryGates:
    def base_kwargs(self):
        return dict(
            balance_usdt=100.0,
            open_positions=0,
            open_symbols=set(),
            equity_peak=100.0,
            equity_now=100.0,
            realized_pnl_today=0.0,
            symbol="BTCUSDT",
            entry_price=100.0,
            stop_loss=98.0,
            take_profit=106.0,
            symbol_info=None,
            emergency_stop=False,
            bot_running=True,
        )

    def test_happy_path(self):
        rm = make_risk()
        decision = rm.check_entry(**self.base_kwargs())
        assert decision.allowed is True
        assert decision.position_quote > 0
        assert decision.quantity > 0
        assert decision.expected_rr is not None

    def test_emergency_stop_blocks(self):
        rm = make_risk()
        kwargs = self.base_kwargs() | {"emergency_stop": True}
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is False
        assert "Emergency stop" in decision.reason

    def test_not_running_blocks(self):
        rm = make_risk()
        decision = rm.check_entry(**(self.base_kwargs() | {"bot_running": False}))
        assert decision.allowed is False
        assert "not running" in decision.reason

    def test_max_positions_blocks(self):
        rm = make_risk()
        kwargs = self.base_kwargs() | {"open_positions": 3}
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is False
        assert "Max open positions" in decision.reason

    def test_duplicate_symbol_blocks(self):
        rm = make_risk()
        kwargs = self.base_kwargs() | {"open_symbols": {"BTCUSDT"}}
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is False
        assert "already open" in decision.reason

    def test_daily_loss_blocks(self):
        rm = make_risk(risk__max_daily_loss_pct=2.0)
        kwargs = self.base_kwargs() | {"realized_pnl_today": -2.5}
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is False
        assert "Daily loss limit" in decision.reason

    def test_drawdown_blocks(self):
        rm = make_risk(risk__max_drawdown_pct=10.0)
        kwargs = self.base_kwargs() | {"equity_peak": 100.0, "equity_now": 89.5}
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is False
        assert "drawdown" in decision.reason

    def test_stablecoin_never_traded(self):
        rm = make_risk()
        for symbol in ("USDCUSDT", "XUSDUSDT", "USDEUSDT", "BFUSDUSDT", "FDUSDUSDT", "USDSUSDT"):
            kwargs = self.base_kwargs() | {"symbol": symbol}
            decision = rm.check_entry(**kwargs)
            assert decision.allowed is False, symbol
            assert "stablecoin" in decision.reason

        # Gold tokens are NOT stablecoins - still tradeable.
        gold = rm.check_entry(**(self.base_kwargs() | {"symbol": "PAXGUSDT"}))
        assert gold.allowed is True

    def test_bad_rr_blocks(self):
        rm = make_risk()
        # TP only 1.5% away vs SL 2% away -> RR 0.75 < 2
        kwargs = self.base_kwargs() | {"take_profit": 101.5}
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is False
        assert "Risk/Reward" in decision.reason

    def test_bad_prices_block(self):
        rm = make_risk()
        kwargs = self.base_kwargs() | {"stop_loss": 105.0}  # SL above entry
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is False
        assert "bracket" in decision.reason

    def test_exchange_filter_min_notional_blocks(self):
        rm = make_risk()
        info = sample_symbol_info()
        # tiny balance => tiny position => below minNotional 5 USDT
        kwargs = self.base_kwargs() | {"balance_usdt": 10.0, "equity_now": 10.0, "equity_peak": 10.0, "symbol_info": info}
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is False
        assert "filter" in decision.reason.lower() or "minNotional" in decision.reason

    def test_exchange_filter_rounds_quantity(self):
        rm = make_risk()
        info = sample_symbol_info()
        kwargs = self.base_kwargs() | {"symbol_info": info}
        decision = rm.check_entry(**kwargs)
        assert decision.allowed is True
        # quantity respects stepSize 0.00001
        assert decision.quantity == pytest.approx(round(decision.quantity, 5), abs=0)
        assert decision.position_quote == pytest.approx(decision.quantity * 100.0, rel=1e-6)
