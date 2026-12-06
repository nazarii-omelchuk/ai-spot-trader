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
import numpy as np
import pandas as pd

from app.exchange.client import BinanceRestClient, BinanceUnavailable, klines_to_dataframe
from app.exchange.filters import SymbolInfo

logger = logging.getLogger(__name__)


def validate_candles(frame: pd.DataFrame, interval: str, *, as_of=None) -> pd.DataFrame:
    """Return a continuous UTC frame containing only fully closed candles.

    Reject conflicting/duplicate, misaligned, missing or impossible observations
    instead of silently manufacturing OHLC paths. The caller supplies ``as_of``
    for deterministic historical replay; live callers use the current UTC time.
    """
    required = ["open", "high", "low", "close", "volume"]
    if frame.empty:
        return frame.copy()
    if any(column not in frame for column in required):
        raise ValueError("Candle frame must contain OHLCV columns")
    out = frame.copy()
    out.index = pd.to_datetime(out.index, utc=True).as_unit("ns")
    if out.index.hasnans or out.index.has_duplicates:
        raise ValueError("Candle times must be valid and unique")
    out = out.sort_index()
    step = pd.Timedelta(seconds=_interval_seconds(interval))
    if any(out.index.asi8 % step.value):
        raise ValueError(f"Candle times are not aligned to {interval}")
    now = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
    now = now.tz_localize("UTC") if now.tzinfo is None else now.tz_convert("UTC")
    expected_end = out.index + step
    if "close_time" in out:
        actual_end = pd.to_datetime(out["close_time"], utc=True)
        if actual_end.isna().any() or not (
            (actual_end >= expected_end - pd.Timedelta(milliseconds=1))
            & (actual_end <= expected_end)
        ).all():
            raise ValueError("Candle close_time does not match its interval")
    out = out.loc[expected_end <= now].copy()
    if out.empty:
        return out
    values = out[required].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (out[["open", "high", "low", "close"]] <= 0).any().any() or (out["volume"] < 0).any():
        raise ValueError("Candle prices/volumes must be finite and valid")
    if ((out["high"] < out[["open", "close", "low"]].max(axis=1)) | (out["low"] > out[["open", "close", "high"]].min(axis=1))).any():
        raise ValueError("Invalid candle OHLC range")
    if len(out) > 1 and not (out.index.to_series().diff().iloc[1:] == step).all():
        raise ValueError(f"Missing {interval} candles; replay cannot cross a data gap")
    out["close_time"] = out.index + step - pd.Timedelta(milliseconds=1)
    out.attrs["interval"] = interval
    out.attrs["closed_through"] = (out.index[-1] + step).isoformat()
    return out


class CandleCache:
    """In-memory OHLCV cache with TTL-based refresh via REST."""

    def __init__(self, client: BinanceRestClient, max_bars: int = 500) -> None:
        self._client = client
        self._max_bars = max_bars
        self._frames: dict[tuple[str, str], Any] = {}
        self._fetched_at: dict[tuple[str, str], float] = {}
        self._fetched_wall: dict[tuple[str, str], float] = {}

    async def get(self, symbol: str, interval: str, limit: int = 300) -> Any:
        """Cache closed bars, refreshing at candle boundaries even within TTL."""
        key = (symbol, interval)
        if limit < 1 or limit > 5000:
            raise ValueError("Candle cache supports 1..5000 closed bars")
        target = max(limit, self._max_bars)
        interval_seconds = _interval_seconds(interval)
        ttl = min(interval_seconds * 0.5, 60.0)
        now = time.monotonic()
        wall_now = pd.Timestamp.now(tz="UTC")
        fetched = self._fetched_at.get(key, 0.0)
        cached = self._frames.get(key)
        boundary_unchanged = cached is not None and bool(len(cached)) and (
            int(wall_now.timestamp()) // interval_seconds
            == int(self._fetched_wall.get(key, 0)) // interval_seconds
        )
        if boundary_unchanged and now - fetched < ttl and len(cached) >= limit:
            return cached.tail(limit)

        klines = []
        end_ms = None
        while len(klines) < target + 1:
            batch_limit = min(target + 1 - len(klines), 1000)
            batch = await self._client.klines(symbol, interval, limit=batch_limit, end_time=end_ms)
            if not batch:
                break
            if end_ms is not None and batch[-1].open_time > end_ms:
                raise ValueError("History pagination did not move backwards")
            klines = batch + klines
            end_ms = batch[0].open_time - 1
            if len(batch) < batch_limit:
                break
        frame = validate_candles(klines_to_dataframe(klines), interval, as_of=wall_now).tail(target)
        self._frames[key] = frame
        self._fetched_at[key] = now
        self._fetched_wall[key] = wall_now.timestamp()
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
        self.price_received_at: dict[str, float] = {}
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
            price = float(close)
            if np.isfinite(price) and price > 0:
                self.prices[symbol] = price
                self.price_received_at[symbol] = time.time()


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
            age = time.time() - self.stream.price_received_at.get(symbol, 0.0)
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
