"""Async SQLAlchemy engine/session and schema bootstrap."""
from __future__ import annotations

import pathlib
from collections.abc import AsyncIterator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import BASE_DIR, settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def _resolve_sqlite_url(url: str) -> str:
    """Make relative SQLite paths absolute against backend/ so the DB location
    does not depend on the process working directory."""
    prefix = "sqlite+aiosqlite:///"
    if not url.startswith(prefix):
        return url
    path = pathlib.Path(url[len(prefix):])
    if not path.is_absolute():
        path = (BASE_DIR / path).resolve()
    return f"{prefix}{path.as_posix()}"


engine: AsyncEngine = create_async_engine(
    _resolve_sqlite_url(settings.database_url),
    echo=False,
    future=True,
)


@event.listens_for(engine.sync_engine, "connect")
def _sqlite_concurrency_pragmas(dbapi_connection, _record) -> None:
    """SQLite write contention resilience.

    The bot loop (SL/TP, signals, snapshots) and API requests write to the same
    SQLite file concurrently. Default journal mode locks the whole database on
    every write, so a second writer fails with 'database is locked' (observed:
    POST /api/bot/stop 500 while a cycle was committing). WAL mode lets readers
    proceed during writes, and busy_timeout makes a competing writer wait in
    line instead of erroring out.
    """
    if not engine.url.drivername.startswith("sqlite"):
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=10000")
    cursor.close()

SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: yield a session, commit on success, rollback on error."""
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Create the data directory (SQLite) and all tables."""
    url = engine.url
    if url.drivername.startswith("sqlite") and url.database:
        pathlib.Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    import app.models  # noqa: F401  (register mappings before create_all)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _ensure_sqlite_columns(conn)


# Lightweight column migrations for existing SQLite databases (create_all does
# not touch tables that already exist). Map: table -> {column: SQL type}.
_ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "positions": {
        "initial_risk": "FLOAT", "initial_quantity": "FLOAT", "remaining_cost_basis": "FLOAT",
        "realized_pnl": "FLOAT NOT NULL DEFAULT 0", "strategy_state": "JSON NOT NULL DEFAULT '{}'",
        "protection_status": "VARCHAR(24) NOT NULL DEFAULT 'none'", "protection_client_id": "VARCHAR(64)",
        "protection_order_list_id": "VARCHAR(64)", "protection_orders": "JSON NOT NULL DEFAULT '[]'",
        "execution_error": "TEXT",
    },
    "trades": {
        "client_order_id": "VARCHAR(64)", "fee_quote": "FLOAT", "fee_breakdown": "JSON NOT NULL DEFAULT '{}'",
        "realized_pnl": "FLOAT", "realized_events": "JSON NOT NULL DEFAULT '[]'",
    },
}


async def _ensure_sqlite_columns(conn) -> None:
    if not engine.url.drivername.startswith("sqlite"):
        return
    for table, columns in _ADDED_COLUMNS.items():
        rows = await conn.exec_driver_sql(f"PRAGMA table_info({table})")
        existing = {row[1] for row in rows.fetchall()}
        for column, sql_type in columns.items():
            if column not in existing:
                await conn.exec_driver_sql(
                    f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"
                )
    await conn.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_trade_client_id ON trades(client_order_id)")
    await conn.exec_driver_sql("UPDATE positions SET initial_quantity=quantity WHERE initial_quantity IS NULL")
    await conn.exec_driver_sql("UPDATE positions SET remaining_cost_basis=CASE WHEN status='closed' THEN 0 ELSE quote_spent END WHERE remaining_cost_basis IS NULL")
    await conn.exec_driver_sql("UPDATE positions SET realized_pnl=COALESCE(pnl,0) WHERE status='closed'")
    # Never invent an original stop after a legacy trailing stop has moved.
    await conn.exec_driver_sql("UPDATE positions SET initial_risk=entry_price-stop_loss WHERE initial_risk IS NULL AND trailing_active=0 AND stop_loss<entry_price")


async def dispose_db() -> None:
    await engine.dispose()
