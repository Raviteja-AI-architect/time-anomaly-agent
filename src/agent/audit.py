"""Audit event helper — every graph node calls this before returning.

Spec: CLAUDE.md hard rule #5
  "Every graph node writes an agent_alert_events row before returning."

This module provides a single coroutine, write_audit_event, that issues one
INSERT INTO agent_alert_events via a raw sqlalchemy.text() statement.
Committing the surrounding transaction is the caller's (node's) responsibility.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_INSERT_SQL = text(
    """
    INSERT INTO agent_alert_events (
        alert_id,
        tenant_id,
        event_type,
        actor_type,
        actor_id,
        metadata,
        reversal_available,
        prior_state_snapshot
    ) VALUES (
        :alert_id,
        :tenant_id,
        :event_type,
        :actor_type,
        :actor_id,
        :metadata,
        :reversal_available,
        :prior_state_snapshot
    )
    """
)


async def write_audit_event(
    session: AsyncSession,
    tenant_id: UUID,
    alert_id: UUID,
    event_type: str,
    metadata: dict[str, Any] | None = None,
    reversal_available: bool = False,
    prior_state_snapshot: dict[str, Any] | None = None,
) -> None:
    """Insert one append-only audit row into agent_alert_events.

    Args:
        session: An open AsyncSession. The caller owns the transaction;
                 this function never calls session.commit().
        tenant_id: UUID of the tenant owning the alert.
        alert_id: UUID of the agent_alert row this event belongs to.
        event_type: Dot-namespaced event label, e.g. 'node.run_detectors'.
        metadata: Arbitrary JSON payload for the event. None produces SQL NULL.
        reversal_available: True when a compensating action is possible.
        prior_state_snapshot: Snapshot of relevant state before the node ran.
                              None produces SQL NULL.
    """
    params: dict[str, Any] = {
        "alert_id": str(alert_id),
        "tenant_id": str(tenant_id),
        "event_type": event_type,
        "actor_type": "agent",
        "actor_id": "time_anomaly",
        "metadata": json.dumps(metadata) if metadata is not None else None,
        "reversal_available": reversal_available,
        "prior_state_snapshot": json.dumps(prior_state_snapshot) if prior_state_snapshot is not None else None,
    }
    await session.execute(_INSERT_SQL, params)
