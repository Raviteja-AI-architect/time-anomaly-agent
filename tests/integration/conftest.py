"""Shared fixtures for integration tests.

Assumes:
  - docker compose up -d postgres has been run
  - alembic upgrade head has been applied (creates tables + taa_app role)
  - ADMIN_URL connects as taa (superuser, bypasses RLS)
  - APP_URL connects as taa_app (non-superuser, RLS enforced)

NullPool is used for both engines so each async context manager gets a fresh
connection that is not shared across event-loop boundaries (pytest-asyncio
gives each test its own loop by default).
"""

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ADMIN_URL = os.getenv(
    "DATABASE_ADMIN_URL", "postgresql+asyncpg://taa:taa@localhost:5432/time_anomaly"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://taa_app:taa_app@localhost:5432/time_anomaly"
)


def _admin_session_factory() -> async_sessionmaker:
    engine = create_async_engine(ADMIN_URL, echo=False, poolclass=pool.NullPool)
    return async_sessionmaker(engine, expire_on_commit=False)


def _app_session_factory() -> async_sessionmaker:
    engine = create_async_engine(APP_URL, echo=False, poolclass=pool.NullPool)
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def admin_session() -> AsyncGenerator[AsyncSession, None]:
    """Superuser session — bypasses RLS, used for test data setup/teardown.
    Yields inside an open transaction; caller must commit explicitly or the
    transaction rolls back on context-manager exit.
    """
    factory = _admin_session_factory()
    async with factory() as session:
        async with session.begin():
            yield session


@asynccontextmanager
async def app_session(tenant_id: UUID) -> AsyncGenerator[AsyncSession, None]:
    """App-role session with RLS tenant_id set — used to verify isolation."""
    factory = _app_session_factory()
    async with factory() as session:
        async with session.begin():
            # asyncpg can't parameterise SET LOCAL; UUID is safe to interpolate directly
            await session.execute(text(f"SET LOCAL app.tenant_id = '{tenant_id}'"))
            yield session
