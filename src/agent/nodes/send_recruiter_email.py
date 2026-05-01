"""send_recruiter_email node — stub outbound recruiter email via Resend.

Spec references:
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - Stub mode: no real Resend API call is made. Logs intent and records audit event.
"""

from __future__ import annotations

from typing import Any

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState


async def send_recruiter_email(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Stub recruiter email node.

    Reads recruiter_email_address from state. If absent or empty, returns an
    error dict immediately. Otherwise logs the email intent (stub — no real
    Resend call), writes one audit event, and returns the updated state fields.
    Never raises.

    Args:
        state: Current graph state. Must contain alert_id, tenant_id,
               recruiter_email_address, recruiter_email_subject, and
               recruiter_email_body.

    Returns:
        A dict of state updates. On success contains current_node and
        error_message (None). On validation failure contains error_message
        and current_node.
    """
    alert_id = state["alert_id"]
    tenant_id = state["tenant_id"]

    try:
        email_address: str | None = state.get("recruiter_email_address")
        if not email_address:
            return {
                "error_message": "No recruiter email address",
                "current_node": "send_recruiter_email",
            }

        # Stub: log intent without making a real Resend API call.
        # In production this would call resend.Emails.send(...).
        email_subject: str | None = state.get("recruiter_email_subject")
        email_body: str | None = state.get("recruiter_email_body")

        # TODO(Phase 7: Resend): open get_tenant_session here and pass real session
        await write_audit_event(
            session=None,  # type: ignore[arg-type]
            tenant_id=tenant_id,
            alert_id=alert_id,
            event_type="node.send_recruiter_email",
            metadata={
                "to": email_address,
                "subject": email_subject,
                "outcome": "sent_stub",
            },
        )

        return {
            "current_node": "send_recruiter_email",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "send_recruiter_email",
        }
