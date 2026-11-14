"""Candle cache + market API endpoints (mocked Binance data)."""
from __future__ import annotations

import httpx
import pytest

from app.exchange.client import BinanceRestClient
from app.market.data import CandleCache
from app.services import runtime

API_KEY = "test-public-key-1234567890"
API_SECRET = "test-secret-key-0987654321"

KLINES = [
    [1710000000000, "100", "110", "95", "105", "12.5", 1710002999999, "1300.5", 120],
    [1710003000000, "105", "120", "104", "118", "30.0", 1710005999999, "3400.0", 300],
]


def mock_client(handler) -> BinanceRestClient:
    return BinanceRestClient(
        api_key=API_KEY,
        api_secret=API_SECRET,
        tld="com",
        timeout=5,
        max_retries=1,
        transport=httpx.MockTransport(handler),
    )


async def test_candle_cache_refreshes_only_within_ttl():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json=KLINES)

    rest = mock_client(handler)
    try:
        cache = CandleCache(rest)
        frame1 = await cache.get("BTCUSDT", "5m", limit=2)
        frame2 = await cache.get("BTCUSDT", "5m", limit=2)
        assert len(frame1) == 2
        assert len(frame2) == 2
        assert calls["count"] == 1  # second call served from cache
    finally:
        await rest.close()


async def test_market_endpoints_with_mocked_service(client, auth_client):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/klines"):
            return httpx.Response(200, json=KLINES)
        if path.endswith("/ticker/price"):
            return httpx.Response(200, json={"symbol": "BTCUSDT", "price": "50000.00"})
        if path.endswith("/ticker/24hr"):
            if "symbols" in request.url.params:
                return httpx.Response(200, json=[{
                    "symbol": "BTCUSDT", "lastPrice": "50000.00", "priceChangePercent": "2.5",
                    "quoteVolume": "123456789", "highPrice": "51000", "lowPrice": "48000",
                }])
            return httpx.Response(200, json=[
                {"symbol": "BTCUSDT", "lastPrice": "50000.00", "priceChangePercent": "2.5",
                 "quoteVolume": "123456789", "highPrice": "51000", "lowPrice": "48000"},
                {"symbol": "ETHUSDT", "lastPrice": "3000.00", "priceChangePercent": "1.0",
                 "quoteVolume": "98765432", "highPrice": "3100", "lowPrice": "2900"},
                {"symbol": "USDCUSDT", "lastPrice": "1.0", "priceChangePercent": "0.0",
                 "quoteVolume": "500000000", "highPrice": "1", "lowPrice": "0.99"},
            ])
        if path.endswith("/exchangeInfo"):
            return httpx.Response(200, json={"symbols": [{
                "symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT",
                "filters": [
                    {"filterType": "PRICE_FILTER", "tickSize": "0.01000000"},
                    {"filterType": "LOT_SIZE", "minQty": "0.00001000", "maxQty": "9000", "stepSize": "0.00001000"},
                    {"filterType": "NOTIONAL", "minNotional": "5.00000000"},
                ],
            }]})
        return httpx.Response(404, json={"code": -1, "msg": "unhandled"})

    rest = mock_client(handler)
    from app.market.data import MarketDataService

    md = MarketDataService.create(rest=rest)
    runtime.set_market_data(md)
    try:
        # ticker
        resp = await auth_client.get("/api/market/ticker/BTCUSDT")
        assert resp.status_code == 200
        data = resp.json()
        assert data["last_price"] == 50000.0
        assert data["quote_volume_24h"] == 123456789

        # price
        resp = await auth_client.get("/api/market/price/BTCUSDT")
        assert resp.json()["price"] == 50000.0

        # top excludes stable pairs and sorts by volume
        resp = await auth_client.get("/api/market/top?limit=10")
        items = resp.json()["items"]
        symbols = [i["symbol"] for i in items]
        assert "USDCUSDT" not in symbols
        assert symbols[0] == "BTCUSDT"

        # filters
        resp = await auth_client.get("/api/market/filters/BTCUSDT")
        f = resp.json()
        assert f["min_notional"] == 5.0
        assert f["tradable"] is True

        # candles
        resp = await auth_client.get("/api/market/candles/BTCUSDT?interval=5m&limit=10")
        data = resp.json()
        assert data["count"] == 2
        assert data["candles"][0]["close"] == 105.0

        # market endpoints require auth
        saved_token = auth_client.headers.pop("Authorization", None)
        assert (await auth_client.get("/api/market/price/BTCUSDT")).status_code == 401
        auth_client.headers["Authorization"] = saved_token
    finally:
        runtime.set_market_data(None)
        await rest.close()


async def test_unknown_symbol_mapped_to_400(auth_client):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"code": -1121, "msg": "Invalid symbol."})

    rest = mock_client(handler)
    from app.market.data import MarketDataService

    md = MarketDataService.create(rest=rest)
    runtime.set_market_data(md)
    try:
        resp = await auth_client.get("/api/market/ticker/NOPEUSDT")
        assert resp.status_code == 400
        assert "Invalid symbol." in resp.json()["detail"]
    finally:
        runtime.set_market_data(None)
        await rest.close()
