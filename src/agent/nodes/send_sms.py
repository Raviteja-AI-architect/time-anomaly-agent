"""send_sms node — stub outbound SMS via Twilio.

Spec references:
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - Stub mode: no real Twilio call is made. Generates sms_conversation_id and
    sms_outreach_sent_at locally.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState


async def send_sms(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Stub outbound SMS node.

    Reads outbound_sms_body from state. If absent or empty, returns an error
    dict immediately. Otherwise generates a conversation ID, records the sent
    timestamp, writes one audit event, and returns the updated state fields.
    Never raises.

    Args:
        state: Current graph state. Must contain alert_id, tenant_id, and
               outbound_sms_body.

    Returns:
        A dict of state updates. On success contains sms_conversation_id,
        sms_outreach_sent_at, current_node, and error_message (None).
        On validation failure contains error_message and current_node.
    """
    alert_id = state["alert_id"]
    tenant_id = state["tenant_id"]

    try:
        body: str | None = state.get("outbound_sms_body")
        if not body:
            return {
                "error_message": "No SMS body to send",
                "current_node": "send_sms",
            }

        sms_conversation_id = str(uuid.uuid4())
        sms_outreach_sent_at = datetime.now(timezone.utc).isoformat()

        # TODO(Phase 5: Twilio): open get_tenant_session here and pass real session
        await write_audit_event(
            session=None,  # type: ignore[arg-type]
            tenant_id=tenant_id,
            alert_id=alert_id,
            event_type="node.send_sms",
            metadata={
                "sms_conversation_id": sms_conversation_id,
                "outcome": "sent_stub",
            },
        )

        return {
            "sms_conversation_id": sms_conversation_id,
            "sms_outreach_sent_at": sms_outreach_sent_at,
            "current_node": "send_sms",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "send_sms",
        }
