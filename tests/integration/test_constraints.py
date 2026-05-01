"""Schema-level constraint tests for migrations 006 + 007.

006 adds placements.employment_type (TEXT NULL) + index on (tenant_id, employment_type).
007 adds exception_registry.period_end_date (DATE NULL) + a CHECK constraint:
    (scope = 'PERMANENT' AND period_end_date IS NULL)
 OR (scope = 'CYCLE'     AND period_end_date IS NOT NULL)

These tests use admin_session (RLS-bypassing) because the behavior under test
is the column existence and the CHECK constraint, not tenant isolation.
"""

import uuid
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.integration.conftest import admin_session


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


# ---------------------------------------------------------------------------
# Migration 006 — placements.employment_type
# ---------------------------------------------------------------------------


async def test_placements_employment_type_column_accepts_null() -> None:
    """employment_type defaults to NULL when not supplied (= unknown classification)."""
    tenant_id = _uuid()
    placement_id = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :n, :s)"),
            {"id": str(tenant_id), "n": "Emp", "s": f"emp-null-{tenant_id}"},
        )
        await sess.execute(
            text(
                "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                " VALUES (:id, :tid, :bh, :cn)"
            ),
            {
                "id": str(placement_id),
                "tid": str(tenant_id),
                "bh": f"bh-emp-null-{placement_id}",
                "cn": "Null Emp",
            },
        )

    async with admin_session() as sess:
        row = await sess.execute(
            text("SELECT employment_type FROM placements WHERE id = :id"),
            {"id": str(placement_id)},
        )
        assert row.scalar() is None
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


async def test_placements_employment_type_column_accepts_w2() -> None:
    """employment_type stores 'W2' for the eligibility check used by C_REG / C_OT."""
    tenant_id = _uuid()
    placement_id = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :n, :s)"),
            {"id": str(tenant_id), "n": "Emp", "s": f"emp-w2-{tenant_id}"},
        )
        await sess.execute(
            text(
                "INSERT INTO placements"
                " (id, tenant_id, bullhorn_id, candidate_name, employment_type)"
                " VALUES (:id, :tid, :bh, :cn, :et)"
            ),
            {
                "id": str(placement_id),
                "tid": str(tenant_id),
                "bh": f"bh-emp-w2-{placement_id}",
                "cn": "W2 Emp",
                "et": "W2",
            },
        )

    async with admin_session() as sess:
        row = await sess.execute(
            text("SELECT employment_type FROM placements WHERE id = :id"),
            {"id": str(placement_id)},
        )
        assert row.scalar() == "W2"
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


async def test_placements_employment_type_index_exists() -> None:
    """Migration 006 creates idx_placements_tenant_employment for the C_REG/C_OT lookup."""
    async with admin_session() as sess:
        row = await sess.execute(
            text(
                "SELECT 1 FROM pg_indexes"
                " WHERE schemaname = 'public'"
                "   AND tablename = 'placements'"
                "   AND indexname = 'idx_placements_tenant_employment'"
            )
        )
        assert row.scalar() == 1


# ---------------------------------------------------------------------------
# Migration 007 — exception_registry CHECK on (scope, period_end_date)
# ---------------------------------------------------------------------------


async def _seed_tenant(slug_prefix: str) -> uuid.UUID:
    tenant_id = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :n, :s)"),
            {"id": str(tenant_id), "n": "Cons", "s": f"{slug_prefix}-{tenant_id}"},
        )
    return tenant_id


async def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


async def test_exception_registry_permanent_with_null_period_end_date_ok() -> None:
    tenant_id = await _seed_tenant("scope-perm-ok")
    exc_id = _uuid()
    try:
        async with admin_session() as sess:
            await sess.execute(
                text(
                    "INSERT INTO exception_registry"
                    " (id, tenant_id, alert_type, entity_id, scope, period_end_date, created_by)"
                    " VALUES (:id, :tid, :atype, :eid, 'PERMANENT', NULL, 'test')"
                ),
                {
                    "id": str(exc_id),
                    "tid": str(tenant_id),
                    "atype": "A1",
                    "eid": f"bh-perm-ok-{exc_id}",
                },
            )
        async with admin_session() as sess:
            row = await sess.execute(
                text("SELECT scope FROM exception_registry WHERE id = :id"),
                {"id": str(exc_id)},
            )
            assert row.scalar() == "PERMANENT"
    finally:
        await _cleanup_tenant(tenant_id)


async def test_exception_registry_permanent_with_period_end_date_rejected() -> None:
    tenant_id = await _seed_tenant("scope-perm-bad")
    exc_id = _uuid()
    try:
        with pytest.raises((IntegrityError, DBAPIError)):
            async with admin_session() as sess:
                await sess.execute(
                    text(
                        "INSERT INTO exception_registry"
                        " (id, tenant_id, alert_type, entity_id, scope, period_end_date, created_by)"
                        " VALUES (:id, :tid, :atype, :eid, 'PERMANENT', :pe, 'test')"
                    ),
                    {
                        "id": str(exc_id),
                        "tid": str(tenant_id),
                        "atype": "A1",
                        "eid": f"bh-perm-bad-{exc_id}",
                        "pe": date(2025, 4, 27),
                    },
                )
    finally:
        await _cleanup_tenant(tenant_id)


async def test_exception_registry_cycle_with_period_end_date_ok() -> None:
    tenant_id = await _seed_tenant("scope-cycle-ok")
    exc_id = _uuid()
    try:
        async with admin_session() as sess:
            await sess.execute(
                text(
                    "INSERT INTO exception_registry"
                    " (id, tenant_id, alert_type, entity_id, scope, period_end_date, created_by)"
                    " VALUES (:id, :tid, :atype, :eid, 'CYCLE', :pe, 'test')"
                ),
                {
                    "id": str(exc_id),
                    "tid": str(tenant_id),
                    "atype": "A1",
                    "eid": f"bh-cycle-ok-{exc_id}",
                    "pe": date(2025, 4, 27),
                },
            )
        async with admin_session() as sess:
            row = await sess.execute(
                text(
                    "SELECT scope, period_end_date FROM exception_registry WHERE id = :id"
                ),
                {"id": str(exc_id)},
            )
            r = row.fetchone()
            assert r[0] == "CYCLE"
            assert r[1] == date(2025, 4, 27)
    finally:
        await _cleanup_tenant(tenant_id)


async def test_exception_registry_cycle_without_period_end_date_rejected() -> None:
    tenant_id = await _seed_tenant("scope-cycle-bad")
    exc_id = _uuid()
    try:
        with pytest.raises((IntegrityError, DBAPIError)):
            async with admin_session() as sess:
                await sess.execute(
                    text(
                        "INSERT INTO exception_registry"
                        " (id, tenant_id, alert_type, entity_id, scope, period_end_date, created_by)"
                        " VALUES (:id, :tid, :atype, :eid, 'CYCLE', NULL, 'test')"
                    ),
                    {
                        "id": str(exc_id),
                        "tid": str(tenant_id),
                        "atype": "A1",
                        "eid": f"bh-cycle-bad-{exc_id}",
                    },
                )
    finally:
        await _cleanup_tenant(tenant_id)
