"""Async SQLAlchemy engine/session and schema bootstrap."""
from __future__ import annotations

import pathlib
from collections.abc import AsyncIterator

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


async def dispose_db() -> None:
    await engine.dispose()
