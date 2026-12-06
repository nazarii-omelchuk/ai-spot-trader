"""Binance REST client tests via httpx.MockTransport (no real network, no orders)."""
from __future__ import annotations

import hashlib
import hmac
import json
import urllib.parse

import httpx
import pytest

from app.exchange.client import (
    API_PREFIX,
    BinanceAPIError,
    BinanceRestClient,
    BinanceUnavailable,
    ExecutionUnknown,
    RateLimitExceeded,
    klines_to_dataframe,
)
from app.exchange.filters import (
    FilterError,
    parse_symbol_info,
    round_step,
    validate_and_round_quantity,
    validate_notional,
    validate_price,
)

API_KEY = "test-public-key-1234567890"
API_SECRET = "test-secret-key-0987654321"


def make_client(handler) -> BinanceRestClient:
    return BinanceRestClient(
        api_key=API_KEY,
        api_secret=API_SECRET,
        tld="com",
        timeout=5,
        max_retries=2,
        transport=httpx.MockTransport(handler),
    )


def test_ping_and_server_time():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == f"{API_PREFIX}/ping":
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"serverTime": 1710000000000})

    async def run():
        async with make_client(handler) as client:
            assert await client.ping() is True
            assert await client.server_time() == 1710000000000

    import asyncio

    asyncio.run(run())
    assert calls == [f"{API_PREFIX}/ping", f"{API_PREFIX}/time"]


def test_klines_parsing_and_dataframe():
    raw = [
        [1710000000000, "100", "110", "95", "105", "12.5", 1710002999999, "1300.5", 120],
        [1710003000000, "105", "120", "104", "118", "30.0", 1710005999999, "3400.0", 300],
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["symbol"] == "BTCUSDT"
        assert request.url.params["interval"] == "5m"
        return httpx.Response(200, json=raw)

    async def run():
        async with make_client(handler) as client:
            klines = await client.klines("BTCUSDT", "5m", limit=2)
            assert len(klines) == 2
            assert klines[0].open == 100.0
            assert klines[1].close == 118.0
            assert klines[0].trades == 120
            frame = klines_to_dataframe(klines)
            assert list(frame.columns) == ["open", "high", "low", "close", "volume", "quote_volume", "trades", "close_time"]
            assert frame.iloc[0]["close_time"].timestamp() == pytest.approx(1710002999.999)
            assert len(frame) == 2
            assert float(frame.iloc[1]["close"]) == 118.0

    import asyncio

    asyncio.run(run())


def test_signed_request_has_valid_hmac():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers.get("X-MBX-APIKEY")
        return httpx.Response(200, json={"balances": []})

    async def run():
        async with make_client(handler) as client:
            await client.account_balances()

    import asyncio

    asyncio.run(run())
    assert captured["key"] == API_KEY
    url = urllib.parse.urlparse(captured["url"])
    params = dict(urllib.parse.parse_qsl(url.query))
    signature = params.pop("signature")
    query = urllib.parse.urlencode(sorted(params.items()))
    expected = hmac.new(API_SECRET.encode(), query.encode(), hashlib.sha256).hexdigest()
    assert signature == expected
    assert "timestamp" in params
    assert "recvWindow" in params


def test_api_error_mapping():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"code": -1121, "msg": "Invalid symbol."})

    async def run():
        async with make_client(handler) as client:
            with pytest.raises(BinanceAPIError) as exc_info:
                await client.price("BADPAIR")
            assert exc_info.value.code == -1121
            assert exc_info.value.status_code == 400
            assert "Invalid symbol." in str(exc_info.value)

    import asyncio

    asyncio.run(run())


def test_retry_on_5xx_then_success():
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(503, text="maintenance")
        return httpx.Response(200, json={"price": "50000.0"})

    async def run():
        async with make_client(handler) as client:
            price = await client.price("BTCUSDT")
            assert price == 50000.0
            assert attempts["count"] == 2

    import asyncio

    asyncio.run(run())


def test_rate_limit_ip_ban_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(418, headers={"Retry-After": "1"}, text="banned")

    async def run():
        async with make_client(handler) as client:
            with pytest.raises(RateLimitExceeded):
                await client.ping()

    import asyncio

    asyncio.run(run())


def test_network_error_raises_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async def run():
        async with make_client(handler) as client:
            with pytest.raises(BinanceUnavailable):
                await client.ping()

    import asyncio

    asyncio.run(run())


@pytest.mark.parametrize("failure", ["timeout", "503", "429", "-1006", "-1007"])
async def test_mutation_is_never_blindly_retried(failure):
    calls = []
    def handler(request):
        calls.append(request)
        assert request.url.params["newClientOrderId"] == "durable-test-order"
        if failure == "timeout":
            raise httpx.ReadTimeout("lost response", request=request)
        if failure in {"503", "429"}:
            return httpx.Response(int(failure), text="unavailable")
        return httpx.Response(400, json={"code": int(failure), "msg": "execution unknown"})
    async with make_client(handler) as client:
        with pytest.raises((ExecutionUnknown, RateLimitExceeded)):
            await client.place_market_order("TESTUSDT", "BUY", 1, "durable-test-order")
    assert len(calls) == 1


async def test_native_oco_uses_market_stop_and_target_with_durable_children():
    def handler(request):
        params = request.url.params
        assert request.method == "POST" and request.url.path == f"{API_PREFIX}/orderList/oco"
        assert params["aboveType"] == "TAKE_PROFIT"
        assert params["belowType"] == "STOP_LOSS"
        assert params["listClientOrderId"] == "native-list"
        assert params["aboveClientOrderId"] == "native-listt"
        assert params["belowClientOrderId"] == "native-lists"
        return httpx.Response(200, json={"orderListId": 42})
    async with make_client(handler) as client:
        assert await client.place_oco("TESTUSDT", 2, 90, 110, "native-list") == {"orderListId": 42}


async def test_order_fill_history_paginates_from_oldest_not_most_recent():
    starts = []
    def handler(request):
        assert request.url.params["orderId"] == "42"
        start = int(request.url.params["fromId"])
        starts.append(start)
        return httpx.Response(200, json=[{"id": value} for value in range(start, min(start+1000, 1001))])
    async with make_client(handler) as client:
        rows = await client.order_trades("TESTUSDT", "42")
    assert starts == [0, 1000]
    assert len(rows) == 1001 and rows[0]["id"] == 0


def test_symbol_filters_parsing_and_validation():
    raw = {
        "symbol": "ABCUSDT",
        "status": "TRADING",
        "baseAsset": "ABC",
        "quoteAsset": "USDT",
        "filters": [
            {"filterType": "PRICE_FILTER", "tickSize": "0.01000000"},
            {"filterType": "LOT_SIZE", "minQty": "0.00100000", "maxQty": "1000", "stepSize": "0.00100000"},
            {"filterType": "NOTIONAL", "minNotional": "10.00000000"},
        ],
    }
    info = parse_symbol_info(raw)
    assert info.tradable is True
    assert info.tick_size == 0.01
    assert info.step_size == 0.001
    assert info.min_notional == 10.0

    # Rounding
    assert round_step(0.00149, 0.001, "floor") == pytest.approx(0.001)
    assert round_step(0.0015, 0.001, "round") == pytest.approx(0.002)
    price = validate_price(info, 123.456789)
    assert price == pytest.approx(123.46)

    qty = validate_and_round_quantity(info, 0.00199)
    assert qty == pytest.approx(0.001)

    # Below min qty
    with pytest.raises(FilterError, match="minQty"):
        validate_and_round_quantity(info, 0.0009)

    # Below min notional
    with pytest.raises(FilterError, match="minNotional"):
        validate_notional(info, 0.001, 5.0)  # 0.005 USDT < 10

    # Valid notional passes
    assert validate_notional(info, 0.001, 20000.0) >= 10.0
