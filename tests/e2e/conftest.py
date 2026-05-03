"""Shared fixtures and seed helpers for e2e tests.

E2e tests require a running Postgres instance (same as integration tests).
Each test creates a unique tenant so rows never collide across test runs.

NullPool is used for both admin seeding sessions AND the app-layer engine
(patched via autouse fixture) so each test gets a fresh connection that is
not shared across event-loop or test boundaries.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date

import pytest
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ADMIN_URL = os.getenv(
    "DATABASE_ADMIN_URL", "postgresql+asyncpg://taa:taa@localhost:5432/time_anomaly"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://taa_app:taa_app@localhost:5432/time_anomaly"
)


@pytest.fixture(autouse=True)
def _nullpool_app_engine(monkeypatch):
    """Replace the module-level pooled engine with a NullPool engine for each test.

    The shared pool in src.db.session._engine causes 'another operation is in
    progress' errors between tests because asyncpg connections from a previous
    test can be returned to the pool in a state that the next test cannot use.
    NullPool gives each async context a fresh connection.
    """
    import src.db.session as session_mod

    null_engine = create_async_engine(APP_URL, echo=False, poolclass=pool.NullPool)
    null_factory = async_sessionmaker(null_engine, expire_on_commit=False)
    monkeypatch.setattr(session_mod, "AsyncSessionLocal", null_factory)


def _admin_engine():
    return create_async_engine(ADMIN_URL, echo=False, poolclass=pool.NullPool)


@asynccontextmanager
async def admin_session() -> AsyncGenerator[AsyncSession, None]:
    """Superuser session — bypasses RLS, used for test data setup."""
    factory = async_sessionmaker(_admin_engine(), expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            yield session


async def seed_tenant(session: AsyncSession) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    slug = f"e2e-{tenant_id.hex[:8]}"
    await session.execute(
        text(
            "INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"
        ),
        {"id": str(tenant_id), "name": "E2E Test Tenant", "slug": slug},
    )
    return tenant_id


async def seed_placement(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    candidate_name: str = "Alice Example",
    client_name: str = "ACME Corp",
    job_title: str = "Software Engineer",
) -> uuid.UUID:
    placement_id = uuid.uuid4()
    bh_id = f"BH-{placement_id.hex[:8]}"
    await session.execute(
        text(
            """
            INSERT INTO placements
                (id, tenant_id, bullhorn_id, candidate_name, job_title, client_name,
                 start_date, status, employment_type)
            VALUES
                (:id, :tid, :bh_id, :cname, :jt, :clt, :start, 'Active', 'W2')
            """
        ),
        {
            "id": str(placement_id),
            "tid": str(tenant_id),
            "bh_id": bh_id,
            "cname": candidate_name,
            "jt": job_title,
            "clt": client_name,
            "start": date(2025, 1, 1),
        },
    )
    return placement_id


async def seed_agent_alert(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    placement_id: uuid.UUID,
    *,
    alert_type: str = "A1",
    period_end: date = date(2025, 3, 7),
    state: str = "NEW",
) -> uuid.UUID:
    alert_id = uuid.uuid4()
    ctx_json = json.dumps({"source": "e2e_test"})
    await session.execute(
        text(
            """
            INSERT INTO agent_alerts
                (id, tenant_id, placement_id, alert_type, severity, state,
                 pay_period_end, pay_period_start, trigger_context)
            VALUES
                (:id, :tid, :pid, :atype, 'MEDIUM', :state,
                 :pend, :pstart, cast(:ctx as json))
            """
        ),
        {
            "id": str(alert_id),
            "tid": str(tenant_id),
            "pid": str(placement_id),
            "atype": alert_type,
            "state": state,
            "pend": period_end,
            "pstart": date(2025, 3, 1),
            "ctx": ctx_json,
        },
    )
    return alert_id


async def fetch_alert_state(session: AsyncSession, alert_id: uuid.UUID) -> dict:
    row = (
        await session.execute(
            text("SELECT state, resolution FROM agent_alerts WHERE id = :id"),
            {"id": str(alert_id)},
        )
    ).fetchone()
    assert row is not None, f"Alert {alert_id} not found"
    return {"state": row.state, "resolution": row.resolution}
