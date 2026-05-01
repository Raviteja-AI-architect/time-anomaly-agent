"""close_alert node — terminal node that persists the final resolution state.

Spec references:
  - CLAUDE.md: terminal node; resolution states include 'Employee corrected',
    'Agent auto-resolved', 'Manually resolved', 'Permanent exception',
    'Cycle exception'.
  - CLAUDE.md hard rule #4: no Bullhorn write here — only agent_alerts update.
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.
  - nodes-builder contract: never raises; on error returns dict with error_message set.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session

_UPDATE_SQL = text(
    """
    UPDATE agent_alerts
       SET state      = :final_state,
           resolved_at = now()
     WHERE id        = :alert_id
       AND tenant_id = :tid
    """
)


async def close_alert(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Persist the final resolution state and write a mandatory audit event.

    Reads state['alert_state'] (the caller must have set this to a closed value
    before routing here) and updates agent_alerts.state + resolved_at.

    Args:
        state: Current graph state.  Must contain alert_id, tenant_id, and
               alert_state (a terminal/resolution value).

    Returns:
        A dict of state updates.  On success: alert_state, current_node,
        error_message=None.  On any failure: error_message set, never raises.
    """
    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]
    # TODO(Phase 4): set_resolution_state node — currently reads
    # state['alert_state'] verbatim from the caller. The BH-write sub-chain
    # (confirm_intent → BH-write → verify_write → close_alert) arrives here
    # with state['alert_state'] still equal to 'AGENT_PROCESSING', which is
    # wrong. Phase 4 must insert a set_resolution_state node before
    # close_alert that maps the path taken to one of:
    #   {EMPLOYEE_CORRECTED, AGENT_AUTO_RESOLVED, MANUALLY_RESOLVED,
    #    PERMANENT_EXCEPTION, CYCLE_EXCEPTION}.
    # Tracking: docs/prompts.md Phase 4 §8, .claude/agents/nodes-builder.md
    # "PLANNED FOR PHASE 4", CLAUDE.md "Phase 4 known issues".
    final_state: str = state["alert_state"]

    try:
        async with get_tenant_session(tenant_id) as session:
            await session.execute(
                _UPDATE_SQL,
                {
                    "final_state": final_state,
                    "alert_id": str(alert_id),
                    "tid": str(tenant_id),
                },
            )

            await write_audit_event(
                session,
                tenant_id,
                alert_id,
                event_type="node.close_alert",
                metadata={"final_state": final_state},
            )

        return {
            "alert_state": final_state,
            "current_node": "close_alert",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "close_alert",
        }
