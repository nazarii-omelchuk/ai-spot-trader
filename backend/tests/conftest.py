"""Shared fixtures.

Environment overrides are applied in a plain (sync, session-scoped, autouse)
fixture so they are set *before* ``app.config`` is imported by any test.
Database tables are created per test and truncated afterwards for isolation.
"""
from __future__ import annotations

import os
import tempfile

import pytest
import pytest_asyncio
from sqlalchemy import delete

# Applied at conftest import time: pytest imports all test modules (which import
# app.config / app.database) during collection, before fixtures run.
_DATA_DIR = tempfile.mkdtemp(prefix="ast_test_")
_TEST_DB = os.path.join(_DATA_DIR, "test.db").replace("\\", "/")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB}"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["BINANCE_API_KEY"] = "test-public-key-1234567890"
os.environ["BINANCE_API_SECRET"] = "test-secret-key-0987654321"
os.environ["PAPER_MODE"] = "true"
os.environ["LIVE_TRADING_ENABLED"] = "false"


@pytest.fixture(scope="session", autouse=True)
def configure_env():
    yield _DATA_DIR


@pytest_asyncio.fixture(autouse=True)
async def database():
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.database import SessionLocal, init_db
    from app.services.settings import ensure_defaults

    await init_db()
    async with SessionLocal() as session:
        await ensure_defaults(session)
    yield
    # Truncate all tables for test isolation.
    import app.models as models

    from app.database import engine

    async with engine.begin() as conn:
        for table in reversed(models.Base.metadata.sorted_tables):
            await conn.execute(delete(table))
    await engine.dispose()
    _ = AsyncSession  # keep import used


@pytest_asyncio.fixture
async def client():
    import httpx

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


@pytest_asyncio.fixture
async def auth_client(client):
    username, password = "trader", "sup3rsafe-password"
    resp = await client.post("/api/auth/setup", json={"username": username, "password": password})
    assert resp.status_code == 201, resp.text
    client.headers["Authorization"] = f"Bearer {resp.json()['token']}"
    yield client
    client.headers.pop("Authorization", None)
