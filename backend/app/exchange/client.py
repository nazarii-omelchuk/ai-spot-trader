"""Async Binance Spot REST client (httpx-based, fully mockable for tests).

Design notes:
- Public market-data endpoints need no keys; signed endpoints use HMAC-SHA256
  with X-MBX-APIKEY header (Spot trading permission only, never withdrawals).
- Read-only transient failures use bounded backoff. Mutations are sent once;
  ambiguous execution must be reconciled by its durable client order ID.
- Secrets are never logged (SecretFilter is active globally as a backstop).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import hmac
import logging
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import settings
from app.exchange.filters import SymbolInfo, parse_symbol_info

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v3"


class BinanceError(Exception):
    """Base class for Binance client errors."""


class BinanceAPIError(BinanceError):
    """Non-retryable API error (HTTP 4xx)."""

    def __init__(self, status_code: int, code: int, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"Binance API error {status_code} (code {code}): {message}")


class BinanceUnavailable(BinanceError):
    """Network error / 5xx after retries."""


class ExecutionUnknown(BinanceUnavailable):
    """A mutation may have reached the exchange. Query its durable client ID."""


class RateLimitExceeded(BinanceError):
    """HTTP 429 (rate limit) or 418 (IP ban)."""


@dataclass(slots=True)
class Kline:
    open_time: int  # ms
    open: float
    high: float
    low: float
    close: float
    volume: float
    close_time: int  # ms
    quote_volume: float
    trades: int


@dataclass(slots=True)
class Balance:
    asset: str
    free: float
    locked: float


@dataclass(slots=True)
class Ticker24h:
    symbol: str
    last_price: float
    price_change_pct: float  # percent
    quote_volume: float
    high_price: float
    low_price: float


class BinanceRestClient:
    """Thin async wrapper around the Binance Spot REST API v3."""

    def __init__(
        self,
        api_key: str | None = None,
        api_secret: str | None = None,
        tld: str | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key if api_key is not None else settings.binance_api_key_value
        self._api_secret = api_secret if api_secret is not None else settings.binance_api_secret_value
        self._tld = tld if tld is not None else settings.binance_tld
        self._timeout = timeout if timeout is not None else settings.binance_rest_timeout
        self._max_retries = max_retries
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["X-MBX-APIKEY"] = self._api_key
        self._http = httpx.AsyncClient(
            base_url=f"https://api.binance.{self._tld}",
            timeout=self._timeout,
            headers=headers,
            transport=transport,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "BinanceRestClient":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.close()

    # --- internals ---

    def _sign_params(self, params: dict[str, Any]) -> str:
        payload = dict(params)
        payload["timestamp"] = int(time.time() * 1000)
        payload["recvWindow"] = 5000
        query = urllib.parse.urlencode(sorted(payload.items()))
        signature = hmac.new(
            self._api_secret.encode(), query.encode(), hashlib.sha256
        ).hexdigest()
        return f"{query}&signature={signature}"

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        signed: bool = False,
    ) -> Any:
        attempt = 0
        delay = 0.5
        last_error: Exception | None = None
        read_only = method.upper() in {"GET", "HEAD"}
        while attempt <= self._max_retries:
            attempt += 1
            try:
                if signed:
                    # Signed query contains only [A-Za-z0-9] values + separators —
                    # safe to inline; httpx will not re-encode them.
                    url = f"{path}?{self._sign_params(params or {})}"
                    response = await self._http.request(method, url)
                else:
                    # Let httpx percent-encode params exactly once.
                    response = await self._http.request(method, path, params=params or {})
            except httpx.RequestError as exc:
                if not read_only:
                    raise ExecutionUnknown(f"Execution status unknown for {method} {path}; reconcile before any retry") from exc
                last_error = BinanceUnavailable(f"Network error: {exc.__class__.__name__}")
                logger.warning("Binance network error on %s (attempt %s)", path, attempt)
                if attempt > self._max_retries:
                    raise last_error from exc
                await asyncio.sleep(delay)
                delay *= 2
                continue

            if response.status_code == 200:
                return response.json()

            if response.status_code in (429, 418):
                retry_after = response.headers.get("Retry-After")
                wait = min(float(retry_after) if retry_after else delay, 10.0)
                if not read_only or response.status_code == 418 or attempt > self._max_retries:
                    raise RateLimitExceeded(
                        f"HTTP {response.status_code}: rate limit / IP ban on {path}"
                    )
                logger.warning("Binance rate limit on %s, waiting %.1fs", path, wait)
                await asyncio.sleep(wait)
                continue

            if 500 <= response.status_code < 600:
                if not read_only:
                    raise ExecutionUnknown(f"Execution status unknown: HTTP {response.status_code} on {path}")
                last_error = BinanceUnavailable(f"HTTP {response.status_code} on {path}")
                if attempt > self._max_retries:
                    raise last_error
                await asyncio.sleep(delay)
                delay *= 2
                continue

            # Non-retryable 4xx
            try:
                body = response.json()
                code = int(body.get("code", response.status_code))
                message = str(body.get("msg", response.text[:200]))
            except Exception:
                code, message = response.status_code, response.text[:200]
            if not read_only and code in {-1006, -1007}:
                raise ExecutionUnknown(f"Execution status unknown (code {code}) on {path}")
            raise BinanceAPIError(response.status_code, code, message)

        raise last_error or BinanceUnavailable(f"Request failed after retries: {path}")

    # --- public market data ---

    async def ping(self) -> bool:
        await self._request("GET", f"{API_PREFIX}/ping")
        return True

    async def server_time(self) -> int:
        data = await self._request("GET", f"{API_PREFIX}/time")
        return int(data["serverTime"])

    async def exchange_info(self, symbols: list[str] | None = None) -> dict[str, SymbolInfo]:
        params: dict[str, Any] = {}
        if symbols:
            # httpx percent-encodes once: -> symbols=%5B%22BTCUSDT%22%5D (Binance-legal form)
            params["symbols"] = "[" + ",".join(f'"{s}"' for s in symbols) + "]"
        data = await self._request("GET", f"{API_PREFIX}/exchangeInfo", params=params)
        return {raw["symbol"]: parse_symbol_info(raw) for raw in data.get("symbols", [])}

    async def klines(
        self,
        symbol: str,
        interval: str,
        limit: int = 500,
        start_time: int | None = None,
        end_time: int | None = None,
    ) -> list[Kline]:
        params: dict[str, Any] = {"symbol": symbol, "interval": interval, "limit": limit}
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        raw = await self._request("GET", f"{API_PREFIX}/klines", params=params)
        return [_parse_kline(row) for row in raw]

    async def ticker_24h(self, symbols: list[str] | None = None) -> list[Ticker24h]:
        params: dict[str, Any] = {}
        if symbols:
            params["symbols"] = "[" + ",".join(f'"{s}"' for s in symbols) + "]"
        data = await self._request("GET", f"{API_PREFIX}/ticker/24hr", params=params)
        rows = data if isinstance(data, list) else [data]
        return [
            Ticker24h(
                symbol=row["symbol"],
                last_price=float(row["lastPrice"]),
                price_change_pct=float(row["priceChangePercent"]),
                quote_volume=float(row["quoteVolume"]),
                high_price=float(row["highPrice"]),
                low_price=float(row["lowPrice"]),
            )
            for row in rows
        ]

    async def price(self, symbol: str) -> float:
        data = await self._request("GET", f"{API_PREFIX}/ticker/price", params={"symbol": symbol})
        return float(data["price"])

    # --- signed trading endpoints (PHASE 7, live mode only) ---

    async def place_market_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        """POST /api/v3/order - MARKET BUY/SELL, FULL response (fills + commissions).

        Requires an API key with Spot Trading permission. The caller is
        responsible for LOT_SIZE/NOTIONAL rounding before this call.
        """
        params: dict[str, Any] = {
            "symbol": symbol,
            "side": side,
            "type": "MARKET",
            "quantity": f"{quantity:.8f}".rstrip("0").rstrip("."),
            "newOrderRespType": "FULL",
        }
        if client_order_id:
            params["newClientOrderId"] = client_order_id
        data = await self._request("POST", f"{API_PREFIX}/order", params=params, signed=True)
        return data

    async def book_ticker(self, symbol: str) -> dict[str, float]:
        row = await self._request("GET", f"{API_PREFIX}/ticker/bookTicker", {"symbol": symbol})
        return {"bid": float(row["bidPrice"]), "ask": float(row["askPrice"])}

    async def query_order(self, symbol: str, client_order_id: str) -> dict[str, Any]:
        return await self._request("GET", f"{API_PREFIX}/order", {"symbol": symbol, "origClientOrderId": client_order_id}, signed=True)

    async def cancel_order(self, symbol: str, client_order_id: str) -> dict[str, Any]:
        return await self._request("DELETE", f"{API_PREFIX}/order", {"symbol": symbol, "origClientOrderId": client_order_id}, signed=True)

    async def order_trades(self, symbol: str, order_id: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        params: dict[str, Any] = {"symbol": symbol, "orderId": order_id, "fromId": 0, "limit": 1000}
        while True:
            page = await self._request("GET", f"{API_PREFIX}/myTrades", params, signed=True)
            rows.extend(page)
            if len(page) < 1000:
                return rows
            params["fromId"] = int(page[-1]["id"]) + 1

    async def place_oco(self, symbol: str, quantity: float, stop_loss: float, take_profit: float,
                        client_order_id: str) -> dict[str, Any]:
        return await self._request("POST", f"{API_PREFIX}/orderList/oco", {
            "symbol": symbol, "side": "SELL", "quantity": f"{quantity:.8f}",
            "listClientOrderId": client_order_id, "aboveClientOrderId": f"{client_order_id}t",
            "belowClientOrderId": f"{client_order_id}s", "aboveType": "TAKE_PROFIT",
            "aboveStopPrice": f"{take_profit:.8f}", "belowType": "STOP_LOSS",
            "belowStopPrice": f"{stop_loss:.8f}", "newOrderRespType": "FULL",
        }, signed=True)

    async def query_order_list(self, client_order_id: str) -> dict[str, Any]:
        return await self._request("GET", f"{API_PREFIX}/orderList", {"origClientOrderId": client_order_id}, signed=True)

    async def cancel_order_list(self, symbol: str, client_order_id: str) -> dict[str, Any]:
        return await self._request("DELETE", f"{API_PREFIX}/orderList", {"symbol": symbol, "listClientOrderId": client_order_id}, signed=True)

    # --- signed account endpoints ---

    async def account_balances(self) -> list[Balance]:
        """GET /api/v3/account — requires API key with Read permission."""
        data = await self._request("GET", f"{API_PREFIX}/account", signed=True)
        return [
            Balance(asset=row["asset"], free=float(row["free"]), locked=float(row["locked"]))
            for row in data.get("balances", [])
        ]


def _parse_kline(row: list) -> Kline:
    return Kline(
        open_time=int(row[0]),
        open=float(row[1]),
        high=float(row[2]),
        low=float(row[3]),
        close=float(row[4]),
        volume=float(row[5]),
        close_time=int(row[6]),
        quote_volume=float(row[7]),
        trades=int(row[8]),
    )


def klines_to_dataframe(klines: list[Kline]):
    """Convert klines to a pandas DataFrame indexed by UTC open time."""
    import pandas as pd

    frame = pd.DataFrame(
        [
            {
                "open": k.open,
                "high": k.high,
                "low": k.low,
                "close": k.close,
                "volume": k.volume,
                "quote_volume": k.quote_volume,
                "trades": k.trades,
                "close_time": pd.to_datetime(k.close_time, unit="ms", utc=True),
            }
            for k in klines
        ],
        index=pd.to_datetime([k.open_time for k in klines], unit="ms", utc=True),
    )
    frame.index.name = "open_time"
    return frame


def utc_ms() -> int:
    """Current UTC time as epoch milliseconds (matches Binance timestamps)."""
    return int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
