"""Integration tests for src/agent/detectors/_helpers.py.

These hit a real Postgres so we verify the actual SQL that suppresses alerts
and short-circuits duplicate work. The session passed to each helper is
RLS-scoped — that's the same contract detectors get at runtime via
get_tenant_session(tenant_id).
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text

from tests.integration.conftest import admin_session, app_session


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


# BRD §Cross-Cutting Rules: open-alert states that count as "already alerting".
OPEN_STATES = ("NEW", "QUEUED", "AGENT_PROCESSING", "WAITING_REPLY", "HITL_PENDING")
CLOSED_STATES = ("RESOLVED_AGENT", "RESOLVED_EMPLOYEE", "RESOLVED_HITL", "PERMANENT_EXCEPTION")


async def _seed_tenant_and_placement() -> tuple[uuid.UUID, uuid.UUID]:
    tenant_id = _uuid()
    placement_id = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :n, :s)"),
            {"id": str(tenant_id), "n": "Helper", "s": f"helper-{tenant_id}"},
        )
        await sess.execute(
            text(
                "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                " VALUES (:id, :tid, :bh, :cn)"
            ),
            {
                "id": str(placement_id),
                "tid": str(tenant_id),
                "bh": f"bh-helper-{placement_id}",
                "cn": "Helper Candidate",
            },
        )
    return tenant_id, placement_id


async def _cleanup(tenant_id: uuid.UUID) -> None:
    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


async def _insert_alert(
    tenant_id: uuid.UUID,
    placement_id: uuid.UUID,
    period_end: date,
    alert_type: str,
    state: str,
) -> uuid.UUID:
    alert_id = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text(
                "INSERT INTO agent_alerts"
                " (id, tenant_id, placement_id, alert_type, state,"
                "  pay_period_end, trigger_context)"
                " VALUES (:id, :tid, :pid, :atype, :state, :pe, '{}'::json)"
            ),
            {
                "id": str(alert_id),
                "tid": str(tenant_id),
                "pid": str(placement_id),
                "atype": alert_type,
                "state": state,
                "pe": period_end,
            },
        )
    return alert_id


# ---------------------------------------------------------------------------
# has_open_alert_for_period
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", OPEN_STATES)
async def test_has_open_alert_returns_true_for_each_open_state(state: str) -> None:
    from src.agent.detectors._helpers import has_open_alert_for_period

    tenant_id, placement_id = await _seed_tenant_and_placement()
    period_end = date(2025, 4, 27)
    try:
        await _insert_alert(tenant_id, placement_id, period_end, "A1", state)
        async with app_session(tenant_id) as sess:
            result = await has_open_alert_for_period(
                sess, tenant_id, placement_id, period_end, "A1"
            )
            assert result is True
    finally:
        await _cleanup(tenant_id)


@pytest.mark.parametrize("state", CLOSED_STATES)
async def test_has_open_alert_returns_false_for_closed_states(state: str) -> None:
    from src.agent.detectors._helpers import has_open_alert_for_period

    tenant_id, placement_id = await _seed_tenant_and_placement()
    period_end = date(2025, 4, 27)
    try:
        await _insert_alert(tenant_id, placement_id, period_end, "A1", state)
        async with app_session(tenant_id) as sess:
            result = await has_open_alert_for_period(
                sess, tenant_id, placement_id, period_end, "A1"
            )
            assert result is False
    finally:
        await _cleanup(tenant_id)


async def test_has_open_alert_distinguishes_alert_type() -> None:
    """An open A1 alert must not suppress a C_REG alert for the same period."""
    from src.agent.detectors._helpers import has_open_alert_for_period

    tenant_id, placement_id = await _seed_tenant_and_placement()
    period_end = date(2025, 4, 27)
    try:
        await _insert_alert(tenant_id, placement_id, period_end, "A1", "NEW")
        async with app_session(tenant_id) as sess:
            assert await has_open_alert_for_period(
                sess, tenant_id, placement_id, period_end, "A1"
            ) is True
            assert await has_open_alert_for_period(
                sess, tenant_id, placement_id, period_end, "C_REG"
            ) is False
    finally:
        await _cleanup(tenant_id)


async def test_has_open_alert_distinguishes_period() -> None:
    """An alert for a different pay period must not suppress today's check."""
    from src.agent.detectors._helpers import has_open_alert_for_period

    tenant_id, placement_id = await _seed_tenant_and_placement()
    period_a = date(2025, 4, 20)
    period_b = date(2025, 4, 27)
    try:
        await _insert_alert(tenant_id, placement_id, period_a, "A1", "NEW")
        async with app_session(tenant_id) as sess:
            assert await has_open_alert_for_period(
                sess, tenant_id, placement_id, period_b, "A1"
            ) is False
    finally:
        await _cleanup(tenant_id)


async def test_has_open_alert_returns_false_when_no_alert_exists() -> None:
    from src.agent.detectors._helpers import has_open_alert_for_period

    tenant_id, placement_id = await _seed_tenant_and_placement()
    try:
        async with app_session(tenant_id) as sess:
            assert await has_open_alert_for_period(
                sess, tenant_id, placement_id, date(2025, 4, 27), "A1"
            ) is False
    finally:
        await _cleanup(tenant_id)


# ---------------------------------------------------------------------------
# has_active_suppression
# ---------------------------------------------------------------------------


async def _insert_exception(
    tenant_id: uuid.UUID,
    placement_id: uuid.UUID,
    alert_type: str,
    scope: str,
    period_end_date: date | None,
) -> uuid.UUID:
    exc_id = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text(
                "INSERT INTO exception_registry"
                " (id, tenant_id, alert_type, entity_type, entity_id,"
                "  scope, period_end_date, created_by)"
                " VALUES (:id, :tid, :atype, 'placement', :eid, :scope, :pe, 'test')"
            ),
            {
                "id": str(exc_id),
                "tid": str(tenant_id),
                "atype": alert_type,
                "eid": str(placement_id),
                "scope": scope,
                "pe": period_end_date,
            },
        )
    return exc_id


async def test_has_active_suppression_permanent_always_matches() -> None:
    from src.agent.detectors._helpers import has_active_suppression

    tenant_id, placement_id = await _seed_tenant_and_placement()
    try:
        await _insert_exception(tenant_id, placement_id, "A1", "PERMANENT", None)
        async with app_session(tenant_id) as sess:
            for pe in (date(2025, 4, 13), date(2025, 4, 20), date(2025, 4, 27)):
                assert await has_active_suppression(
                    sess, tenant_id, placement_id, pe, "A1"
                ) is True
    finally:
        await _cleanup(tenant_id)


async def test_has_active_suppression_cycle_matches_only_specific_period() -> None:
    from src.agent.detectors._helpers import has_active_suppression

    tenant_id, placement_id = await _seed_tenant_and_placement()
    target = date(2025, 4, 27)
    try:
        await _insert_exception(tenant_id, placement_id, "A1", "CYCLE", target)
        async with app_session(tenant_id) as sess:
            assert await has_active_suppression(
                sess, tenant_id, placement_id, target, "A1"
            ) is True
            assert await has_active_suppression(
                sess, tenant_id, placement_id, date(2025, 4, 20), "A1"
            ) is False
    finally:
        await _cleanup(tenant_id)


async def test_has_active_suppression_distinguishes_alert_type() -> None:
    from src.agent.detectors._helpers import has_active_suppression

    tenant_id, placement_id = await _seed_tenant_and_placement()
    try:
        await _insert_exception(tenant_id, placement_id, "A1", "PERMANENT", None)
        async with app_session(tenant_id) as sess:
            assert await has_active_suppression(
                sess, tenant_id, placement_id, date(2025, 4, 27), "A1"
            ) is True
            assert await has_active_suppression(
                sess, tenant_id, placement_id, date(2025, 4, 27), "C_REG"
            ) is False
    finally:
        await _cleanup(tenant_id)


async def test_has_active_suppression_distinguishes_placement() -> None:
    from src.agent.detectors._helpers import has_active_suppression

    tenant_id, placement_id = await _seed_tenant_and_placement()
    other_placement = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text(
                "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                " VALUES (:id, :tid, :bh, :cn)"
            ),
            {
                "id": str(other_placement),
                "tid": str(tenant_id),
                "bh": f"bh-other-{other_placement}",
                "cn": "Other",
            },
        )
    try:
        await _insert_exception(tenant_id, placement_id, "A1", "PERMANENT", None)
        async with app_session(tenant_id) as sess:
            assert await has_active_suppression(
                sess, tenant_id, placement_id, date(2025, 4, 27), "A1"
            ) is True
            assert await has_active_suppression(
                sess, tenant_id, other_placement, date(2025, 4, 27), "A1"
            ) is False
    finally:
        await _cleanup(tenant_id)


async def test_has_active_suppression_returns_false_when_no_row() -> None:
    from src.agent.detectors._helpers import has_active_suppression

    tenant_id, placement_id = await _seed_tenant_and_placement()
    try:
        async with app_session(tenant_id) as sess:
            assert await has_active_suppression(
                sess, tenant_id, placement_id, date(2025, 4, 27), "A1"
            ) is False
    finally:
        await _cleanup(tenant_id)
