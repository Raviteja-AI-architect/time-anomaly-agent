"""FastAPI router: POST /api/v1/sms/inbound.

Validates the Twilio request signature, looks up the active SMS conversation for
the inbound phone number, dispatches to the conversation state machine, and returns
a TwiML reply or 204 when no reply is needed.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, Query, Request, Response
from sqlalchemy import text
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

from src.config.settings import settings
from src.db.session import get_tenant_session
from src.sms.conversation import handle_inbound_reply

router = APIRouter()

_ACTIVE_CONVERSATION = text(
    """
    SELECT sc.id
    FROM sms_conversations sc
    JOIN agent_alerts aa ON aa.id = sc.alert_id
    WHERE sc.phone_number  = :phone
      AND sc.tenant_id     = :tenant_id
      AND sc.conversation_state NOT IN ('COMPLETED', 'TIMED_OUT')
      AND aa.state NOT IN ('RESOLVED', 'CLOSED')
    ORDER BY sc.created_at DESC
    LIMIT 1
    """
)


def _check_twilio_signature(request: Request, form_params: dict[str, str]) -> None:
    """Raise HTTP 403 if the Twilio signature header is absent or invalid."""
    signature = request.headers.get("X-Twilio-Signature", "")
    validator = RequestValidator(settings.TWILIO_AUTH_TOKEN)
    if not validator.validate(str(request.url), form_params, signature):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")


@router.post("/api/v1/sms/inbound")
async def inbound_sms(
    request: Request,
    tenant_id: UUID = Query(...),
    From: str = Form(...),
    Body: str = Form(""),
) -> Response:
    """Receive an inbound Twilio SMS webhook for a specific tenant.

    The ``tenant_id`` query parameter identifies the tenant whose Twilio messaging
    service received the message (set in the Twilio console webhook URL).

    Returns 200 + TwiML when the state machine needs to send a reply, 204 otherwise.
    """
    form_data = await request.form()
    form_params = {k: str(v) for k, v in form_data.items()}
    _check_twilio_signature(request, form_params)

    async with get_tenant_session(tenant_id) as session:
        row = (
            await session.execute(
                _ACTIVE_CONVERSATION,
                {"phone": From, "tenant_id": str(tenant_id)},
            )
        ).fetchone()

    if row is None:
        return Response(status_code=204)

    conversation_id: UUID = UUID(str(row.id))
    action = await handle_inbound_reply(tenant_id, conversation_id, Body)

    if action.reply_sms:
        twiml = MessagingResponse()
        twiml.message(action.reply_sms)
        return Response(content=str(twiml), media_type="application/xml")

    return Response(status_code=204)
