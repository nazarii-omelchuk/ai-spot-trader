"""Tradable universe helpers: quote assets we never trade (stablecoins etc.)."""
from __future__ import annotations

STABLE_BASES = frozenset(
    {
        "USDC", "FDUSD", "TUSD", "BUSD", "DAI", "EUR", "GBP", "AEUR",
        "USDP", "USD1", "RLUSD", "U", "RWUSD", "BFUSD",
    }
)


def is_stable_quote(symbol: str, quote: str = "USDT") -> bool:
    """True when `symbol` (e.g. USDCUSDT) quotes against a stablecoin-like base."""
    if not symbol.endswith(quote):
        return False
    return symbol[: -len(quote)] in STABLE_BASES
