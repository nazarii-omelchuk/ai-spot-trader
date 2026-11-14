"""Market data endpoints (real Binance data, read-only)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.api.deps import CurrentUser, DBSession
from app.exchange.client import BinanceAPIError, BinanceUnavailable, RateLimitExceeded
from app.exchange.filters import FilterError
from app.services.runtime import get_market_data

router = APIRouter(prefix="/api/market", tags=["market"])


class BinanceStatus(BaseModel):
    reachable: bool
    server_time_ms: int | None = None
    latency_ms: float | None = None
    error: str | None = None


@router.get("/status", response_model=BinanceStatus)
async def binance_status(_user: CurrentUser) -> BinanceStatus:
    md = get_market_data()
    start = _monotonic()
    try:
        server_time = await md.rest.server_time()
    except BinanceUnavailable as exc:
        return BinanceStatus(reachable=False, error=str(exc))
    except RateLimitExceeded as exc:
        return BinanceStatus(reachable=False, error=str(exc))
    except Exception as exc:  # noqa: BLE001
        return BinanceStatus(reachable=False, error=f"{exc.__class__.__name__}: {exc}")
    return BinanceStatus(reachable=True, server_time_ms=server_time, latency_ms=round((_monotonic() - start) * 1000, 1))


@router.get("/ticker/{symbol}")
async def ticker(symbol: str, _user: CurrentUser):
    md = get_market_data()
    try:
        tickers = await md.rest.ticker_24h([symbol.upper()])
    except BinanceAPIError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    except (BinanceUnavailable, RateLimitExceeded) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not tickers:
        raise HTTPException(status_code=404, detail="Symbol not found")
    t = tickers[0]
    return {
        "symbol": t.symbol,
        "last_price": t.last_price,
        "price_change_pct_24h": t.price_change_pct,
        "quote_volume_24h": t.quote_volume,
        "high_24h": t.high_price,
        "low_24h": t.low_price,
    }


@router.get("/price/{symbol}")
async def price(symbol: str, _user: CurrentUser):
    md = get_market_data()
    try:
        return {"symbol": symbol.upper(), "price": await md.last_price(symbol.upper())}
    except BinanceAPIError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    except (BinanceUnavailable, RateLimitExceeded) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/top")
async def top_symbols(_user: CurrentUser, limit: int = Query(20, ge=1, le=100)):
    """Top USDT pairs by 24h quote volume (liquidity filter preview)."""
    md = get_market_data()
    try:
        tickers = await md.rest.ticker_24h()
    except (BinanceUnavailable, RateLimitExceeded) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    usdt = [t for t in tickers if t.symbol.endswith("USDT") and not _is_stable_pair(t.symbol)]
    usdt.sort(key=lambda t: t.quote_volume, reverse=True)
    return {
        "count": len(usdt[:limit]),
        "items": [
            {
                "symbol": t.symbol,
                "last_price": t.last_price,
                "price_change_pct_24h": t.price_change_pct,
                "quote_volume_24h": t.quote_volume,
            }
            for t in usdt[:limit]
        ],
    }


_STABLE_BASES = {"USDC", "FDUSD", "TUSD", "BUSD", "DAI", "EUR", "GBP", "AEUR", "USDP"}


def _is_stable_pair(symbol: str) -> bool:
    return symbol[:-4] in _STABLE_BASES


@router.get("/filters/{symbol}")
async def symbol_filters(symbol: str, _user: CurrentUser):
    md = get_market_data()
    try:
        infos = await md.ensure_symbol_infos([symbol.upper()])
    except BinanceAPIError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    except (BinanceUnavailable, RateLimitExceeded) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    info = infos.get(symbol.upper())
    if info is None:
        raise HTTPException(status_code=404, detail="Symbol not found")
    return {
        "symbol": info.symbol,
        "status": info.status,
        "base_asset": info.base_asset,
        "quote_asset": info.quote_asset,
        "tick_size": info.tick_size,
        "step_size": info.step_size,
        "min_qty": info.min_qty,
        "max_qty": info.max_qty,
        "min_notional": info.min_notional,
        "tradable": info.tradable,
    }


@router.get("/candles/{symbol}")
async def candles(
    _user: CurrentUser,
    symbol: str,
    interval: str = Query("5m"),
    limit: int = Query(200, ge=10, le=500),
):
    md = get_market_data()
    try:
        frame = await md.candles.get(symbol.upper(), interval, limit=limit)
    except (ValueError, FilterError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (BinanceUnavailable, RateLimitExceeded) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    frame = frame.reset_index()
    return {
        "symbol": symbol.upper(),
        "interval": interval,
        "count": int(len(frame)),
        "candles": [
            {
                "open_time": row.open_time.isoformat(),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
            }
            for row in frame.itertuples(index=False)
        ],
    }


def _monotonic() -> float:
    import time

    return time.monotonic()
