"""Database engine configuration: SQLite concurrency pragmas (WAL + busy timeout).

The bot loop and API endpoints write concurrently; default journal mode made a
second writer fail with 'database is locked' (observed: POST /api/bot/stop 500
while a cycle committed). These pragmas are the fix - verified on the engine.
"""
from __future__ import annotations

from sqlalchemy import text

from app.database import engine


async def test_sqlite_pragmas_applied_on_connect():
    if not engine.url.drivername.startswith("sqlite"):
        return  # pragma: no cover - non-SQLite deployment

    async with engine.connect() as conn:
        journal = (await conn.exec_driver_sql("PRAGMA journal_mode")).scalar()
        busy_timeout = (await conn.exec_driver_sql("PRAGMA busy_timeout")).scalar()
        synchronous = (await conn.exec_driver_sql("PRAGMA synchronous")).scalar()

    assert str(journal).lower() == "wal"
    assert busy_timeout == 10000
    assert synchronous in (1, 2)  # NORMAL (1) or FULL/EXTRA - never 0/OFF


async def test_concurrent_writers_do_not_fail_with_locked():
    """Two sessions writing at once: with busy_timeout the second writer waits
    instead of raising OperationalError('database is locked')."""
    from app.models import ErrorLog

    async def write_many(tag: str) -> int:
        async with engine.begin() as conn:
            for i in range(50):
                await conn.execute(
                    text(
                        "INSERT INTO error_log (level, source, message, created_at)"
                        " VALUES ('INFO', :src, :msg, CURRENT_TIMESTAMP)"
                    ),
                    {"src": f"test_{tag}", "msg": f"row {i}"},
                )
        return 50

    import asyncio

    results = await asyncio.gather(write_many("a"), write_many("b"))
    assert results == [50, 50]

    async with engine.begin() as conn:
        from sqlalchemy import func, select

        count = await conn.scalar(
            select(func.count()).select_from(ErrorLog).where(ErrorLog.source.in_(["test_a", "test_b"]))
        )
        assert count == 100


async def test_legacy_execution_migration_preserves_cost_and_unknown_original_risk():
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.database import _ensure_sqlite_columns
    legacy = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with legacy.begin() as conn:
            await conn.exec_driver_sql("CREATE TABLE positions (id INTEGER PRIMARY KEY, quantity FLOAT, quote_spent FLOAT, status TEXT, pnl FLOAT, entry_price FLOAT, stop_loss FLOAT, trailing_active BOOLEAN)")
            await conn.exec_driver_sql("CREATE TABLE trades (id INTEGER PRIMARY KEY)")
            await conn.exec_driver_sql("INSERT INTO positions VALUES (1,2,200,'open',NULL,100,95,0),(2,3,300,'open',NULL,100,102,1),(3,4,400,'closed',25,100,95,0)")
            await _ensure_sqlite_columns(conn)
            await _ensure_sqlite_columns(conn)  # idempotent restart
            rows = (await conn.exec_driver_sql("SELECT id, initial_quantity, remaining_cost_basis, realized_pnl, initial_risk FROM positions ORDER BY id")).all()
            assert tuple(rows[0]) == (1, 2, 200, 0, 5)
            assert tuple(rows[1]) == (2, 3, 300, 0, None)
            assert tuple(rows[2]) == (3, 4, 0, 25, 5)
            cols = {row[1] for row in (await conn.exec_driver_sql("PRAGMA table_info(trades)")).all()}
            assert {"client_order_id", "fee_quote", "fee_breakdown", "realized_events"} <= cols
    finally:
        await legacy.dispose()
