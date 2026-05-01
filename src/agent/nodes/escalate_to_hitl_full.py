"""escalate_to_hitl_full node — full HITL handoff when automated resolution is exhausted.

Spec references:
  - CLAUDE.md operating model: "Detect → Agent Action → Wait/Recheck → Escalate to HITL → Close."
  - CLAUDE.md hard rule #8: BTE actions are ALWAYS HITL; this is a full escalation.
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.

Used when: business outreach has failed or no employee response after SLA exhaustion.
No deeplink is generated — the human reviewer uses the dashboard to action the full case.
No bullhorn imports permitted in this file — hard rule #8 boundary.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session

_UPDATE_SQL = text(
    """
    UPDATE agent_alerts
       SET state = :new_state
     WHERE id        = :alert_id
       AND tenant_id = :tid
    """
)


async def escalate_to_hitl_full(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Perform a full HITL escalation — hand the alert off to human reviewers.

    Sets alert_state to 'HITL_PENDING', generates a unique hitl_request_id,
    stamps hitl_queued_at, sets the recommended action label for the dashboard,
    updates agent_alerts, and writes a mandatory audit event.

    No deeplink is generated for full escalations; the reviewer uses the dashboard
    to navigate to all relevant records.

    Args:
        state: Current graph state. Must contain alert_id and tenant_id.

    Returns:
        A dict of state updates. On success: alert_state='HITL_PENDING',
        hitl_request_id, hitl_recommended_action, hitl_queued_at, current_node,
        error_message=None.
        On any failure: error_message set, current_node set, never raises.
    """
    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]

    try:
        hitl_request_id = uuid.uuid4()
        hitl_queued_at = datetime.now(timezone.utc).isoformat()
        hitl_recommended_action = (
            "Full HITL escalation — review alert and contact employee"
        )
        new_state = "HITL_PENDING"

        async with get_tenant_session(tenant_id) as session:
            await session.execute(
                _UPDATE_SQL,
                {
                    "new_state": new_state,
                    "alert_id": str(alert_id),
                    "tid": str(tenant_id),
                },
            )

            await write_audit_event(
                session,
                tenant_id,
                alert_id,
                event_type="node.escalate_to_hitl_full",
                metadata={
                    "hitl_request_id": str(hitl_request_id),
                    "hitl_recommended_action": hitl_recommended_action,
                    "hitl_queued_at": hitl_queued_at,
                },
            )

        return {
            "alert_state": new_state,
            "hitl_request_id": hitl_request_id,
            "hitl_recommended_action": hitl_recommended_action,
            "hitl_queued_at": hitl_queued_at,
            "current_node": "escalate_to_hitl_full",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "escalate_to_hitl_full",
        }
