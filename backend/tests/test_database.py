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
