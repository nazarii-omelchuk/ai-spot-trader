"""Tradable universe helpers: quote assets we never trade (stablecoins etc.).

Two rules, so a newly listed stablecoin (XUSD, USDE, USDS...) is caught even
before the explicit list is updated:

1. explicit STABLE_BASES set (fiat-pegged / exchange margin assets);
2. any base asset with "USD" in its name is by construction dollar-pegged.

Gold tokens (PAXG, XAUT) are NOT stablecoins and remain tradeable.
"""
from __future__ import annotations

STABLE_BASES = frozenset(
    {
        "USDC", "FDUSD", "TUSD", "BUSD", "DAI", "EUR", "GBP", "AEUR",
        "USDP", "USD1", "RLUSD", "U", "RWUSD", "BFUSD", "EURI",
        # 2026 additions observed live on Binance:
        "XUSD", "USDE", "USDEB", "USDS", "USDSOLD", "USDSB", "SUSD",
    }
)


def is_stable_base(base: str) -> bool:
    """True when a base asset (e.g. 'USDC') is stablecoin/fiat-pegged."""
    upper = base.upper()
    return upper in STABLE_BASES or "USD" in upper


def is_stable_quote(symbol: str, quote: str = "USDT") -> bool:
    """True when `symbol` (e.g. USDCUSDT) quotes against a stablecoin-like base."""
    if not symbol.endswith(quote):
        return False
    return is_stable_base(symbol[: -len(quote)])
