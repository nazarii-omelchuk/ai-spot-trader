"""Process-wide runtime services (market data now, bot runner later)."""
from __future__ import annotations

from app.market.data import MarketDataService

_market_data: MarketDataService | None = None
_binance_online: bool = False


def set_market_data(service: MarketDataService) -> None:
    global _market_data
    _market_data = service


def get_market_data() -> MarketDataService:
    if _market_data is None:
        raise RuntimeError("MarketDataService is not initialized (app lifespan not run?)")
    return _market_data


def set_binance_online(value: bool) -> None:
    global _binance_online
    _binance_online = value


def is_binance_online() -> bool:
    return _binance_online


def try_get_market_data() -> MarketDataService | None:
    """Like get_market_data but returns None when the service was never set
    (tests, or degraded startup). Callers must handle the offline case."""
    return _market_data
