from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.config.settings import settings

_engine = create_async_engine(settings.DATABASE_URL, echo=False)
_AdminEngine = create_async_engine(settings.DATABASE_ADMIN_URL, echo=False)

AsyncSessionLocal = async_sessionmaker(_engine, expire_on_commit=False)
AdminSessionLocal = async_sessionmaker(_AdminEngine, expire_on_commit=False)


@asynccontextmanager
async def get_admin_session() -> AsyncGenerator[AsyncSession, None]:
    """Admin session — bypasses RLS for platform-level operations (e.g. user auth lookup)."""
    async with AdminSessionLocal() as session:
        async with session.begin():
            yield session


@asynccontextmanager
async def get_tenant_session(tenant_id: UUID) -> AsyncGenerator[AsyncSession, None]:
    """Yield an async session with RLS app.tenant_id set for the transaction."""
    if tenant_id is None:
        msg = "tenant_id is required for get_tenant_session; refusing to run without RLS scope"
        raise ValueError(msg)
    async with AsyncSessionLocal() as session:
        async with session.begin():
            # asyncpg can't parameterise SET LOCAL; UUID is safe to interpolate
            await session.execute(text(f"SET LOCAL app.tenant_id = '{tenant_id}'"))
            yield session
