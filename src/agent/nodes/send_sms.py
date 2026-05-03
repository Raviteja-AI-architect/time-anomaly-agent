"""send_sms node — send outbound SMS via Twilio and create a conversation row.

Spec references:
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.
  - CLAUDE.md hard rule #1: multi-tenant; opens get_tenant_session for all DB writes.
  - nodes-builder contract: never raises; on error returns dict with error_message set.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session
from src.sms.conversation import AWAITING_INITIAL
from src.sms.twilio_client import send_sms as twilio_send_sms

_INSERT_CONVERSATION = text(
    """
    INSERT INTO sms_conversations
        (id, tenant_id, alert_id, phone_number, conversation_state, turns,
         last_outbound_at)
    VALUES
        (:id, :tenant_id, :alert_id, :phone_number, :conversation_state, :turns,
         now())
    ON CONFLICT (alert_id) DO NOTHING
    """
).bindparams(bindparam("turns", type_=JSONB()))


async def send_sms(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Send an outbound SMS via Twilio and create an sms_conversations row.

    Reads ``outbound_sms_body`` and ``phone_number`` from state.  If either is
    absent this node returns an error dict immediately.  On success it creates
    an sms_conversations row in AWAITING_INITIAL state, logs one audit event,
    and returns the updated state fields.  Never raises.

    Args:
        state: Current graph state.  Must contain alert_id, tenant_id,
               outbound_sms_body, and phone_number.

    Returns:
        A dict of state updates.  On success: sms_conversation_id,
        sms_outreach_sent_at, current_node, error_message (None).
        On failure: error_message and current_node.
    """
    alert_id = state["alert_id"]
    tenant_id = state["tenant_id"]

    try:
        body: str | None = state.get("outbound_sms_body")
        if not body:
            return {"error_message": "No SMS body to send", "current_node": "send_sms"}

        phone_number: str | None = state.get("phone_number")
        if not phone_number:
            return {
                "error_message": "No phone_number in state for SMS send",
                "current_node": "send_sms",
            }

        sms_conversation_id = str(uuid.uuid4())
        sms_outreach_sent_at = datetime.now(timezone.utc).isoformat()

        message_sid = await twilio_send_sms(
            tenant_id=tenant_id,
            to_phone=phone_number,
            body=body,
            alert_id=alert_id,
        )

        async with get_tenant_session(tenant_id) as session:
            await session.execute(
                _INSERT_CONVERSATION,
                {
                    "id": sms_conversation_id,
                    "tenant_id": str(tenant_id),
                    "alert_id": str(alert_id),
                    "phone_number": phone_number,
                    "conversation_state": AWAITING_INITIAL,
                    "turns": [{"direction": "outbound", "body": body}],
                },
            )
            await write_audit_event(
                session=session,
                tenant_id=tenant_id,
                alert_id=alert_id,
                event_type="node.send_sms",
                metadata={
                    "sms_conversation_id": sms_conversation_id,
                    "message_sid": message_sid,
                    "outcome": "sent",
                },
            )

        return {
            "sms_conversation_id": sms_conversation_id,
            "sms_outreach_sent_at": sms_outreach_sent_at,
            "current_node": "send_sms",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {"error_message": str(exc), "current_node": "send_sms"}
