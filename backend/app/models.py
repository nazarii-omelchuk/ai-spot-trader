"""ORM models.

Timestamps are stored as naive UTC (SQLite has no timezone type) — all
writers must use :func:`utcnow`.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> dt.datetime:
    """Naive UTC timestamp for consistent storage/comparison."""
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class Setting(Base):
    """Key/JSON settings store (e.g. bot_settings)."""

    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class BotState(Base):
    """Singleton row (id=1) with the runner status."""

    __tablename__ = "bot_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    status: Mapped[str] = mapped_column(String(24), default="stopped")  # stopped/starting/running/stopping/emergency_stopped
    mode: Mapped[str] = mapped_column(String(16), default="paper")  # paper/live
    emergency_stop: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    stopped_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    last_sync_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Position(Base):
    """Open/closed position lifecycle (paper or live)."""

    __tablename__ = "positions"
    __table_args__ = (Index("ix_positions_status_symbol", "status", "symbol"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    mode: Mapped[str] = mapped_column(String(16), default="paper")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open/closed/cancelled
    quantity: Mapped[float] = mapped_column(Float, default=0.0)
    entry_price: Mapped[float] = mapped_column(Float, default=0.0)
    quote_spent: Mapped[float] = mapped_column(Float, default=0.0)
    fees_paid: Mapped[float] = mapped_column(Float, default=0.0)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    initial_risk: Mapped[float | None] = mapped_column(Float, nullable=True)  # entry - SL, frozen for trailing
    initial_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    remaining_cost_basis: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_pnl: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    strategy_state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")
    protection_status: Mapped[str] = mapped_column(String(24), default="none", server_default="none")
    protection_client_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    protection_order_list_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    protection_orders: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default="[]")
    execution_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    trailing_active: Mapped[bool] = mapped_column(Boolean, default=False)
    reason_open: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason_close: Mapped[str | None] = mapped_column(Text, nullable=True)
    pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Trade(Base):
    """Log of executed orders (each row = one filled/failed order)."""

    __tablename__ = "trades"
    __table_args__ = (Index("ix_trades_symbol_time", "symbol", "executed_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)
    signal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    side: Mapped[str] = mapped_column(String(8))  # BUY/SELL
    order_type: Mapped[str] = mapped_column(String(16), default="MARKET")
    quantity: Mapped[float] = mapped_column(Float, default=0.0)
    price: Mapped[float] = mapped_column(Float, default=0.0)
    quote_quantity: Mapped[float] = mapped_column(Float, default=0.0)
    fee: Mapped[float] = mapped_column(Float, default=0.0)
    fee_asset: Mapped[str] = mapped_column(String(16), default="USDT")
    mode: Mapped[str] = mapped_column(String(16), default="paper")
    status: Mapped[str] = mapped_column(String(16), default="FILLED")  # FILLED/PARTIALLY_FILLED/REJECTED/FAILED
    exchange_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    fee_quote: Mapped[float | None] = mapped_column(Float, nullable=True)
    fee_breakdown: Mapped[dict[str, float]] = mapped_column(JSON, default=dict, server_default="{}")
    realized_pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_events: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default="[]")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class OrderIntent(Base):
    """Durable write-ahead journal. Unknown requests are queried, never resent."""

    __tablename__ = "order_intents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64), unique=True)
    active_key: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)
    symbol: Mapped[str] = mapped_column(String(20))
    side: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(24), default="pending")
    request: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    response: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class SignalRecord(Base):
    """Generated trading signals (kept for analytics / AI module)."""

    __tablename__ = "signals"
    __table_args__ = (Index("ix_signals_symbol_time", "symbol", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    direction: Mapped[str] = mapped_column(String(8), default="LONG")  # LONG/NONE
    score: Mapped[float] = mapped_column(Float, default=0.0)
    timeframe: Mapped[str] = mapped_column(String(8), default="5m")
    mode: Mapped[str] = mapped_column(String(16), default="paper")
    indicators: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="generated")  # generated/accepted/rejected/executed
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class EquitySnapshot(Base):
    """Periodic portfolio valuation (balance chart source)."""

    __tablename__ = "equity_snapshots"
    __table_args__ = (Index("ix_equity_time", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), default="paper")
    total_value: Mapped[float] = mapped_column(Float, default=0.0)
    usdt_balance: Mapped[float] = mapped_column(Float, default=0.0)
    unrealized_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    realized_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class BacktestResult(Base):
    """Persisted backtest runs (PHASE 4)."""

    __tablename__ = "backtest_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), default="backtest")
    symbol: Mapped[str] = mapped_column(String(20))
    timeframe: Mapped[str] = mapped_column(String(8))
    strategy: Mapped[str] = mapped_column(String(64))
    start: Mapped[str] = mapped_column(String(32))
    end: Mapped[str] = mapped_column(String(32))
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class ErrorLog(Base):
    """Application/daemon error journal."""

    __tablename__ = "error_log"
    __table_args__ = (Index("ix_error_time", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[str] = mapped_column(String(16), default="ERROR")
    source: Mapped[str] = mapped_column(String(64), default="app")
    message: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
