"""wait_for_reply node — pause the graph and enqueue an SLA timer.

Spec references:
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - Transitions agent_alerts.state to 'WAITING_REPLY' and calls schedule_sla_timer
    with a default 24-hour (1440-minute) window.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.agent.timers import schedule_sla_timer
from src.db.session import get_tenant_session

_DEFAULT_SLA_MINUTES = 1440  # 24 hours

_UPDATE_ALERT_STATE = text(
    """
    UPDATE agent_alerts
    SET state = 'WAITING_REPLY'
    WHERE id = :alert_id
      AND tenant_id = :tenant_id
    """
)


async def wait_for_reply(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Pause the graph, set alert state to WAITING_REPLY, and schedule an SLA timer.

    Computes fire_at as now(UTC) + 1440 minutes, updates agent_alerts.state via
    DB, enqueues the SLA timer, writes one audit event, then returns.
    Never raises.

    Args:
        state: Current graph state. Must contain alert_id and tenant_id.

    Returns:
        A dict of state updates. On success contains alert_state
        ('WAITING_REPLY'), sla_fire_at (ISO string), current_node, and
        error_message (None). On any failure contains error_message and
        current_node.
    """
    alert_id = state["alert_id"]
    tenant_id = state["tenant_id"]

    try:
        fire_at: datetime = datetime.now(timezone.utc) + timedelta(minutes=_DEFAULT_SLA_MINUTES)

        async with get_tenant_session(tenant_id) as session:
            await session.execute(
                _UPDATE_ALERT_STATE,
                {"alert_id": str(alert_id), "tenant_id": str(tenant_id)},
            )

            await schedule_sla_timer(alert_id, fire_at, tenant_id=tenant_id)

            await write_audit_event(
                session=session,
                tenant_id=tenant_id,
                alert_id=alert_id,
                event_type="node.wait_for_reply",
                metadata={
                    "sla_fire_at": fire_at.isoformat(),
                    "sla_minutes": _DEFAULT_SLA_MINUTES,
                },
            )

        return {
            "alert_state": "WAITING_REPLY",
            "sla_fire_at": fire_at.isoformat(),
            "current_node": "wait_for_reply",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "wait_for_reply",
        }
