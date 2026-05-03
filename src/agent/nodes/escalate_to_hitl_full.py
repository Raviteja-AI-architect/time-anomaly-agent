"""escalate_to_hitl_full node — full HITL handoff when automated resolution is exhausted.

Spec references:
  - CLAUDE.md operating model: "Detect → Agent Action → Wait/Recheck → Escalate to HITL → Close."
  - CLAUDE.md hard rule #8: BTE actions are ALWAYS HITL; this is a full escalation.
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.

Phase 7: Sends biz_outreach_request_recruiter email before queuing in dashboard.
Email send failure is non-fatal — escalation continues regardless.
No bullhorn imports permitted in this file — hard rule #8 boundary.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session
from src.email.resend_client import send_email
from src.email.templates import biz_outreach_request_recruiter

_PLACEMENT_QUERY = text(
    "SELECT candidate_name, client_name FROM placements WHERE id = :pid AND tenant_id = :tid"
)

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

        # Send biz_outreach_request_recruiter email before queuing in dashboard.
        # Failure is non-fatal: log and continue so escalation always completes.
        recruiter_email: str | None = state.get("recruiter_email_address")
        if recruiter_email:
            try:
                placement_id: UUID | None = state.get("placement_id")
                period_end: date | None = state.get("period_end_date")
                async with get_tenant_session(tenant_id) as _sess:
                    placement_row = (
                        await _sess.execute(
                            _PLACEMENT_QUERY,
                            {"pid": str(placement_id), "tid": str(tenant_id)},
                        )
                    ).fetchone() if placement_id else None
                    candidate_name = (
                        placement_row.candidate_name if placement_row else "Employee"
                    )
                    client_name = placement_row.client_name if placement_row else ""
                    rendered = await biz_outreach_request_recruiter(
                        _sess, tenant_id,
                        candidate_name=candidate_name,
                        client_name=client_name,
                        period_end=period_end or date.today(),
                    )
                await send_email(
                    tenant_id, recruiter_email,
                    rendered.subject, rendered.body_html, rendered.body_text,
                    alert_id=alert_id, template_key="biz_outreach_request_recruiter",
                )
            except Exception:  # noqa: BLE001
                pass  # email failure must not abort HITL escalation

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
