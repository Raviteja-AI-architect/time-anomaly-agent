"""request_human_reverse_dnw node — queues a HITL request to reverse a DNW in BTE.

Spec references:
  - CLAUDE.md hard rule #8: BTE actions are ALWAYS HITL. The agent NEVER logs into BTE.
  - CLAUDE.md action authority split: "reverse DNW in BTE" is HITL-only.
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.

No BH1 API calls are made. The node prepares a deeplink + recommended action and
queues the reversal request for a human reviewer. (Hard rule: no bullhorn imports here.)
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


async def request_human_reverse_dnw(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Queue a HITL request to reverse a DNW mark in BTE.

    Sets alert_state to 'HITL_PENDING', generates a unique hitl_request_id,
    stamps hitl_queued_at, sets the recommended action label and a BTE deeplink
    for the human reviewer, updates agent_alerts, and writes a mandatory audit event.

    Args:
        state: Current graph state. Must contain alert_id, tenant_id, placement_id.

    Returns:
        A dict of state updates. On success: alert_state='HITL_PENDING',
        hitl_request_id, hitl_recommended_action, hitl_deeplink_url,
        hitl_queued_at, current_node, error_message=None.
        On any failure: error_message set, current_node set, never raises.
    """
    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]
    placement_id = state.get("placement_id")

    try:
        hitl_request_id = uuid.uuid4()
        hitl_queued_at = datetime.now(timezone.utc).isoformat()
        hitl_recommended_action = "Reverse DNW in BTE"
        hitl_deeplink_url = (
            "https://app.bullhornstaffing.com/BullhornStaffing/OpenWindow.cfm"
            f"?entity=Timesheet&id={placement_id}"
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
                event_type="node.request_human_reverse_dnw",
                metadata={
                    "hitl_request_id": str(hitl_request_id),
                    "hitl_recommended_action": hitl_recommended_action,
                    "hitl_deeplink_url": hitl_deeplink_url,
                    "hitl_queued_at": hitl_queued_at,
                },
            )

        return {
            "alert_state": new_state,
            "hitl_request_id": hitl_request_id,
            "hitl_recommended_action": hitl_recommended_action,
            "hitl_deeplink_url": hitl_deeplink_url,
            "hitl_queued_at": hitl_queued_at,
            "current_node": "request_human_reverse_dnw",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "request_human_reverse_dnw",
        }
