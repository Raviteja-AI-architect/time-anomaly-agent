"""load_alert node — hydrates TimeAnomalyAlertState from the agent_alerts DB row.

Spec references:
  - CLAUDE.md hard rule #4: no irreversible actions without confirm_intent; this
    node is read-only so no confirm_intent/verify_write cycle is needed.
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

_QUERY = text(
    """
    SELECT placement_id, alert_type, severity, state, pay_period_end
    FROM agent_alerts
    WHERE id = :id
      AND tenant_id = :tid
    LIMIT 1
    """
)


async def load_alert(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Hydrate alert fields from agent_alerts into state.

    Reads the alert_id and tenant_id already present in state, queries
    agent_alerts, and returns a state-patch dict.  Writes one audit event
    regardless of outcome.  Never raises.

    Args:
        state: Current graph state.  Must contain ``alert_id`` and ``tenant_id``.

    Returns:
        A dict of state updates.  On success the dict contains placement_id,
        period_end_date, alert_type, severity, alert_state, current_node, and
        error_message (None).  On any failure the dict contains error_message
        (non-None) and current_node.
    """
    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]

    try:
        async with get_tenant_session(tenant_id) as session:
            result = await session.execute(_QUERY, {"id": str(alert_id), "tid": str(tenant_id)})
            row = result.fetchone()

            if row is None:
                await write_audit_event(
                    session=session,
                    tenant_id=tenant_id,
                    alert_id=alert_id,
                    event_type="node.load_alert",
                    metadata={"outcome": "not_found"},
                )
                return {
                    "error_message": f"Alert {alert_id} not found",
                    "current_node": "load_alert",
                }

            await write_audit_event(
                session=session,
                tenant_id=tenant_id,
                alert_id=alert_id,
                event_type="node.load_alert",
                metadata={"outcome": "loaded", "alert_type": row.alert_type},
            )

            return {
                "placement_id": UUID(str(row.placement_id)),
                "period_end_date": row.pay_period_end,
                "alert_type": row.alert_type,
                "severity": row.severity,
                "alert_state": row.state,
                "current_node": "load_alert",
                "error_message": None,
            }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "load_alert",
        }
