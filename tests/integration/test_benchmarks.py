"""Integration tests for src/agent/benchmarks.py — HistoricalAverageProvider.

BRD §Group C — C_VARIANCE:
- basis ∈ {employee, placement, role, client}
- lookback window: variance_lookback_periods (default 8)
- insufficient data: < 3 historical periods for the chosen basis → return None
- the period being scored (period_end_date) is excluded from the average
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from tests.integration.conftest import admin_session, app_session


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


async def _seed_tenant() -> uuid.UUID:
    tenant_id = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :n, :s)"),
            {"id": str(tenant_id), "n": "Bench", "s": f"bench-{tenant_id}"},
        )
    return tenant_id


async def _cleanup(tenant_id: uuid.UUID) -> None:
    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


async def _seed_placement(
    tenant_id: uuid.UUID,
    *,
    job_title: str | None = None,
    client_name: str | None = None,
) -> uuid.UUID:
    placement_id = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text(
                "INSERT INTO placements"
                " (id, tenant_id, bullhorn_id, candidate_name, job_title, client_name)"
                " VALUES (:id, :tid, :bh, :cn, :jt, :clt)"
            ),
            {
                "id": str(placement_id),
                "tid": str(tenant_id),
                "bh": f"bh-bench-{placement_id}",
                "cn": "Bench Cand",
                "jt": job_title,
                "clt": client_name,
            },
        )
    return placement_id


async def _seed_timesheets(
    tenant_id: uuid.UUID,
    placement_id: uuid.UUID,
    weeks: list[tuple[date, Decimal]],
) -> None:
    async with admin_session() as sess:
        for week_ending, total_hours in weeks:
            await sess.execute(
                text(
                    "INSERT INTO timesheets"
                    " (id, tenant_id, bullhorn_id, placement_id, week_ending,"
                    "  total_hours, status)"
                    " VALUES (:id, :tid, :bh, :pid, :we, :th, 'Submitted')"
                ),
                {
                    "id": str(_uuid()),
                    "tid": str(tenant_id),
                    "bh": f"bh-ts-{_uuid()}",
                    "pid": str(placement_id),
                    "we": week_ending,
                    "th": total_hours,
                },
            )


# ---------------------------------------------------------------------------
# basis = 'employee' (== filter by placement_id)
# ---------------------------------------------------------------------------


async def test_employee_basis_returns_average_of_history() -> None:
    from src.agent.benchmarks import HistoricalAverageProvider

    tenant_id = await _seed_tenant()
    placement_id = await _seed_placement(tenant_id)
    try:
        await _seed_timesheets(
            tenant_id,
            placement_id,
            [
                (date(2025, 4, 6), Decimal("40.0")),
                (date(2025, 4, 13), Decimal("44.0")),
                (date(2025, 4, 20), Decimal("36.0")),
            ],
        )
        async with app_session(tenant_id) as sess:
            provider = HistoricalAverageProvider(sess)
            expected = await provider.get_expected(
                placement_id=placement_id,
                period_end_date=date(2025, 4, 27),
                basis="employee",
                lookback_periods=8,
            )
            assert expected == Decimal("40.00")
    finally:
        await _cleanup(tenant_id)


async def test_employee_basis_returns_none_when_fewer_than_three_periods() -> None:
    from src.agent.benchmarks import HistoricalAverageProvider

    tenant_id = await _seed_tenant()
    placement_id = await _seed_placement(tenant_id)
    try:
        await _seed_timesheets(
            tenant_id,
            placement_id,
            [
                (date(2025, 4, 13), Decimal("40.0")),
                (date(2025, 4, 20), Decimal("44.0")),
            ],
        )
        async with app_session(tenant_id) as sess:
            provider = HistoricalAverageProvider(sess)
            assert await provider.get_expected(
                placement_id=placement_id,
                period_end_date=date(2025, 4, 27),
                basis="employee",
                lookback_periods=8,
            ) is None
    finally:
        await _cleanup(tenant_id)


async def test_employee_basis_excludes_period_being_scored() -> None:
    """The period_end_date row itself is not part of its own benchmark."""
    from src.agent.benchmarks import HistoricalAverageProvider

    tenant_id = await _seed_tenant()
    placement_id = await _seed_placement(tenant_id)
    try:
        await _seed_timesheets(
            tenant_id,
            placement_id,
            [
                (date(2025, 4, 6), Decimal("40.0")),
                (date(2025, 4, 13), Decimal("40.0")),
                (date(2025, 4, 20), Decimal("40.0")),
                (date(2025, 4, 27), Decimal("80.0")),  # the outlier we're scoring
            ],
        )
        async with app_session(tenant_id) as sess:
            provider = HistoricalAverageProvider(sess)
            expected = await provider.get_expected(
                placement_id=placement_id,
                period_end_date=date(2025, 4, 27),
                basis="employee",
                lookback_periods=8,
            )
            assert expected == Decimal("40.00")
    finally:
        await _cleanup(tenant_id)


async def test_employee_basis_lookback_window_caps_history() -> None:
    """Older periods beyond lookback_periods do not contribute to the average."""
    from src.agent.benchmarks import HistoricalAverageProvider

    tenant_id = await _seed_tenant()
    placement_id = await _seed_placement(tenant_id)
    try:
        # 10 historical weeks: oldest 7 are 100h, newest 3 are 40h.
        weeks: list[tuple[date, Decimal]] = []
        for i in range(10, 0, -1):
            week_ending = date(2025, 4, 27) - timedelta(weeks=i)
            hours = Decimal("100.0") if i > 3 else Decimal("40.0")
            weeks.append((week_ending, hours))
        await _seed_timesheets(tenant_id, placement_id, weeks)
        async with app_session(tenant_id) as sess:
            provider = HistoricalAverageProvider(sess)
            expected = await provider.get_expected(
                placement_id=placement_id,
                period_end_date=date(2025, 4, 27),
                basis="employee",
                lookback_periods=3,
            )
            # Only the newest 3 (each 40h) should count.
            assert expected == Decimal("40.00")
    finally:
        await _cleanup(tenant_id)


# ---------------------------------------------------------------------------
# basis = 'role' (job_title across the tenant)
# ---------------------------------------------------------------------------


async def test_role_basis_averages_across_placements_with_same_job_title() -> None:
    from src.agent.benchmarks import HistoricalAverageProvider

    tenant_id = await _seed_tenant()
    role_a_p1 = await _seed_placement(tenant_id, job_title="RN")
    role_a_p2 = await _seed_placement(tenant_id, job_title="RN")
    role_b_p1 = await _seed_placement(tenant_id, job_title="LPN")
    try:
        # RN history — three weeks, each 36h on two placements (avg = 36)
        await _seed_timesheets(tenant_id, role_a_p1, [
            (date(2025, 4, 6), Decimal("36.0")),
            (date(2025, 4, 13), Decimal("36.0")),
        ])
        await _seed_timesheets(tenant_id, role_a_p2, [
            (date(2025, 4, 20), Decimal("36.0")),
        ])
        # LPN history — should be ignored when basis = role for an RN
        await _seed_timesheets(tenant_id, role_b_p1, [
            (date(2025, 4, 6), Decimal("80.0")),
            (date(2025, 4, 13), Decimal("80.0")),
            (date(2025, 4, 20), Decimal("80.0")),
        ])
        async with app_session(tenant_id) as sess:
            provider = HistoricalAverageProvider(sess)
            expected = await provider.get_expected(
                placement_id=role_a_p1,
                period_end_date=date(2025, 4, 27),
                basis="role",
                lookback_periods=8,
            )
            assert expected == Decimal("36.00")
    finally:
        await _cleanup(tenant_id)


# ---------------------------------------------------------------------------
# basis = 'client' (client_name across the tenant)
# ---------------------------------------------------------------------------


async def test_client_basis_averages_across_placements_with_same_client() -> None:
    from src.agent.benchmarks import HistoricalAverageProvider

    tenant_id = await _seed_tenant()
    acme_p1 = await _seed_placement(tenant_id, client_name="Acme")
    acme_p2 = await _seed_placement(tenant_id, client_name="Acme")
    other = await _seed_placement(tenant_id, client_name="Other")
    try:
        await _seed_timesheets(tenant_id, acme_p1, [
            (date(2025, 4, 6), Decimal("40.0")),
            (date(2025, 4, 13), Decimal("40.0")),
        ])
        await _seed_timesheets(tenant_id, acme_p2, [
            (date(2025, 4, 20), Decimal("40.0")),
        ])
        await _seed_timesheets(tenant_id, other, [
            (date(2025, 4, 6), Decimal("100.0")),
            (date(2025, 4, 13), Decimal("100.0")),
            (date(2025, 4, 20), Decimal("100.0")),
        ])
        async with app_session(tenant_id) as sess:
            provider = HistoricalAverageProvider(sess)
            expected = await provider.get_expected(
                placement_id=acme_p1,
                period_end_date=date(2025, 4, 27),
                basis="client",
                lookback_periods=8,
            )
            assert expected == Decimal("40.00")
    finally:
        await _cleanup(tenant_id)


async def test_unknown_basis_raises() -> None:
    """The detector must not silently fall through to a wrong basis."""
    from src.agent.benchmarks import HistoricalAverageProvider

    tenant_id = await _seed_tenant()
    placement_id = await _seed_placement(tenant_id)
    try:
        async with app_session(tenant_id) as sess:
            provider = HistoricalAverageProvider(sess)
            with pytest.raises(ValueError):
                await provider.get_expected(
                    placement_id=placement_id,
                    period_end_date=date(2025, 4, 27),
                    basis="bogus",
                    lookback_periods=8,
                )
    finally:
        await _cleanup(tenant_id)
