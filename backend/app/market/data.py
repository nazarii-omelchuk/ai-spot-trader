"""Market data service: kline cache, price feed, WebSocket stream manager."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.exchange.client import BinanceRestClient, BinanceUnavailable, klines_to_dataframe
from app.exchange.filters import SymbolInfo

logger = logging.getLogger(__name__)


class CandleCache:
    """In-memory OHLCV cache with TTL-based refresh via REST."""

    def __init__(self, client: BinanceRestClient, max_bars: int = 500) -> None:
        self._client = client
        self._max_bars = max_bars
        self._frames: dict[tuple[str, str], Any] = {}
        self._fetched_at: dict[tuple[str, str], float] = {}

    async def get(self, symbol: str, interval: str, limit: int = 300) -> Any:
        """Return a pandas DataFrame; refresh when older than half the interval."""
        import pandas as pd

        key = (symbol, interval)
        ttl = _interval_seconds(interval) * 0.5
        now = time.monotonic()
        fetched = self._fetched_at.get(key, 0.0)
        cached = self._frames.get(key)
        if cached is not None and now - fetched < ttl and len(cached) >= min(limit, self._max_bars):
            return cached.tail(limit)

        klines = await self._client.klines(symbol, interval, limit=self._max_bars)
        frame = klines_to_dataframe(klines)
        self._frames[key] = frame
        self._fetched_at[key] = now
        return frame.tail(limit)


_INTERVAL_SECONDS: dict[str, int] = {
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "2h": 7200,
    "4h": 14400,
    "6h": 21600,
    "8h": 28800,
    "12h": 43200,
    "1d": 86400,
}


def _interval_seconds(interval: str) -> int:
    if interval not in _INTERVAL_SECONDS:
        raise ValueError(f"Unsupported interval: {interval}")
    return _INTERVAL_SECONDS[interval]


@dataclass
class StreamStatus:
    connected: bool = False
    last_message_at: float = 0.0
    reconnects: int = 0
    last_error: str | None = None


class KlineStream:
    """Binance combined kline WebSocket with auto-reconnect + backoff.

    Keeps the latest kline per `symbol@interval` in `self.prices` (close price)
    so the bot/dashboard always has a fresh price without REST polling.
    """

    def __init__(self, streams: list[str], tld: str = "com") -> None:
        self._streams = [s.lower() for s in streams]
        self._tld = tld
        self.status = StreamStatus()
        self.prices: dict[str, float] = {}
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    @property
    def url(self) -> str:
        joined = "/".join(self._streams)
        return f"wss://stream.binance.{self._tld}:9443/stream?streams={joined}"

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._run(), name="binance-kline-ws")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait_for(self._task, timeout=5)

    async def _run(self) -> None:
        import websockets

        delay = 1.0
        while not self._stop.is_set():
            try:
                async with websockets.connect(
                    self.url, ping_interval=20, ping_timeout=10, open_timeout=10
                ) as ws:
                    logger.info("Binance WS connected (%s streams)", len(self._streams))
                    self.status.connected = True
                    self.status.last_error = None
                    delay = 1.0
                    while not self._stop.is_set():
                        try:
                            message = await asyncio.wait_for(ws.recv(), timeout=60)
                        except TimeoutError:
                            continue
                        self.status.last_message_at = time.time()
                        self._handle(json.loads(message))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — reconnect on any stream error
                self.status.connected = False
                self.status.last_error = f"{exc.__class__.__name__}: {exc}"
                self.status.reconnects += 1
                logger.warning("Binance WS disconnected, reconnect in %.1fs (%s)", delay, exc)
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.wait_for(self._stop.wait(), timeout=delay)
                delay = min(delay * 2, 60.0)
        self.status.connected = False

    def _handle(self, message: dict[str, Any]) -> None:
        data = message.get("data", {})
        kline = data.get("k")
        if not kline:
            return
        symbol = kline.get("s")
        close = kline.get("c")
        if symbol and close is not None:
            self.prices[symbol] = float(close)


@dataclass
class MarketDataService:
    """Aggregates REST cache + live WS prices; created at app startup."""

    rest: BinanceRestClient
    candles: CandleCache
    symbol_infos: dict[str, SymbolInfo] = field(default_factory=dict)
    stream: KlineStream | None = None
    _watch_symbols: list[str] = field(default_factory=list)

    @classmethod
    def create(cls, rest: BinanceRestClient | None = None) -> "MarketDataService":
        if rest is None:
            rest = BinanceRestClient()
        return cls(rest=rest, candles=CandleCache(rest))

    async def close(self) -> None:
        if self.stream is not None:
            await self.stream.stop()
        await self.rest.close()

    async def ensure_symbol_infos(self, symbols: list[str]) -> dict[str, SymbolInfo]:
        missing = [s for s in symbols if s not in self.symbol_infos]
        if missing:
            self.symbol_infos.update(await self.rest.exchange_info(missing))
        return {s: self.symbol_infos[s] for s in symbols if s in self.symbol_infos}

    async def last_price(self, symbol: str) -> float:
        """Prefer WS price when fresh (< 3 intervals), else REST."""
        if self.stream is not None and symbol in self.stream.prices:
            age = time.time() - (self.stream.status.last_message_at or 0)
            if age < 120:
                return self.stream.prices[symbol]
        return await self.rest.price(symbol)

    async def start_stream(self, symbols: list[str], interval: str = "5m") -> None:
        streams = [f"{s.lower()}@kline_{interval}" for s in symbols]
        if self.stream is not None and self._watch_symbols == symbols:
            return
        if self.stream is not None:
            await self.stream.stop()
        self._watch_symbols = list(symbols)
        self.stream = KlineStream(streams)
        self.stream.start()
