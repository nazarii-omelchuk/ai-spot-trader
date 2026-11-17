"""Universe filter: the bot never trades stablecoin/dollar-pegged pairs."""
from __future__ import annotations

from app.market.universe import is_stable_base, is_stable_quote


def test_known_stable_pairs_excluded():
    for symbol in (
        "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "BUSDUSDT", "DAIUSDT",
        "EURUSDT", "AEURUSDT", "EURIUSDT", "USDPUSDT", "USD1USDT",
        "RLUSDUSDT", "RWUSDUSDT", "BFUSDUSDT", "USDSUSDT",
    ):
        assert is_stable_quote(symbol) is True, symbol


def test_2026_binance_stablecoins_caught():
    """Assets listed after the explicit list was written - caught by the
    'USD' substring rule so the list never lags the exchange again."""
    for symbol in ("XUSDUSDT", "USDEUSDT", "USDEBUSDT", "USDSUSDT", "SUSDUSDT", "USDSOLDUSDT"):
        assert is_stable_quote(symbol) is True, symbol
        assert is_stable_base(symbol[: -len("USDT")]) is True


def test_volatile_pairs_not_excluded():
    for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "DODOUSDT", "LUNCUSDT", "SHELLUSDT"):
        assert is_stable_quote(symbol) is False, symbol


def test_gold_tokens_are_not_stablecoins():
    """PAXG/XAUT track gold with real volatility - tradeable by design."""
    assert is_stable_quote("PAXGUSDT") is False
    assert is_stable_quote("XAUTUSDT") is False


def test_non_usdt_quote_ignored():
    """The bot only trades USDT-quoted pairs; others are not its universe."""
    assert is_stable_quote("BTCUSDC") is False
    assert is_stable_quote("ETHFDUSD") is False
