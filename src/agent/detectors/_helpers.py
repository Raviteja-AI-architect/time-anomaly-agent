"""Detector-side DB queries — pure read paths used by every detector.

The session passed in must already be tenant-scoped via get_tenant_session(tenant_id);
RLS makes a redundant tenant_id predicate unnecessary for correctness, but we
keep it in the WHERE clause defensively so a misconfigured caller can't read
across tenants by accident.

SQL shape mirrors BRD §Cross-Cutting Rules. Open-alert states and exception
scopes come from there too — if the BRD changes, change this file.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


# BRD §Cross-Cutting Rules — Duplicate alert check.
# An alert in any of these states is considered "open" and suppresses a new candidate.
_OPEN_ALERT_STATES: tuple[str, ...] = (
    "NEW",
    "QUEUED",
    "AGENT_PROCESSING",
    "WAITING_REPLY",
    "HITL_PENDING",
)


async def has_open_alert_for_period(
    session: AsyncSession,
    tenant_id: UUID,
    placement_id: UUID,
    period_end_date: date,
    alert_type: str,
) -> bool:
    """True iff an open alert already exists for (tenant, placement, period, alert_type).

    Uses pay_period_end as the period key (the schema column name; BRD calls it
    period_end_date). Detectors short-circuit when this returns True so they
    don't double-fire on the same period.
    """
    stmt = text(
        "SELECT 1 FROM agent_alerts"
        " WHERE tenant_id = :tenant_id"
        "   AND placement_id = :placement_id"
        "   AND pay_period_end = :period_end"
        "   AND alert_type = :alert_type"
        "   AND state = ANY(:open_states)"
        " LIMIT 1"
    )
    result = await session.execute(
        stmt,
        {
            "tenant_id": str(tenant_id),
            "placement_id": str(placement_id),
            "period_end": period_end_date,
            "alert_type": alert_type,
            "open_states": list(_OPEN_ALERT_STATES),
        },
    )
    return result.scalar() is not None


async def has_active_suppression(
    session: AsyncSession,
    tenant_id: UUID,
    placement_id: UUID,
    period_end_date: date,
    alert_type: str,
) -> bool:
    """True iff a PERMANENT or matching CYCLE exception suppresses this alert.

    Per BRD: PERMANENT applies to every period; CYCLE applies only to the period
    whose period_end_date matches the as-of period being detected.
    """
    stmt = text(
        "SELECT 1 FROM exception_registry"
        " WHERE tenant_id = :tenant_id"
        "   AND entity_type = 'placement'"
        "   AND entity_id = :placement_id"
        "   AND alert_type = :alert_type"
        "   AND ("
        "        scope = 'PERMANENT'"
        "        OR (scope = 'CYCLE' AND period_end_date = :period_end)"
        "   )"
        " LIMIT 1"
    )
    result = await session.execute(
        stmt,
        {
            "tenant_id": str(tenant_id),
            "placement_id": str(placement_id),
            "alert_type": alert_type,
            "period_end": period_end_date,
        },
    )
    return result.scalar() is not None
