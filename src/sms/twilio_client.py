"""Twilio outbound SMS client.

Wraps the synchronous Twilio SDK in asyncio.run_in_executor so it never blocks
the event loop.  Audit logging is intentionally omitted here — the calling graph
node (send_sms) owns the single agent_alert_events row per CLAUDE.md rule #5.
"""

from __future__ import annotations

import asyncio
import functools
from uuid import UUID

from twilio.rest import Client

from src.config.settings import settings


async def send_sms(
    tenant_id: UUID,
    to_phone: str,
    body: str,
    *,
    alert_id: UUID,
) -> str:
    """Send an outbound SMS via Twilio.

    Args:
        tenant_id: UUID of the owning tenant (reserved for per-tenant messaging
                   service selection in future; not used in the current impl).
        to_phone: E.164-formatted destination phone number.
        body: Plain-text SMS body.
        alert_id: UUID of the associated agent_alert row.

    Returns:
        The Twilio MessageSid string for the sent message.
    """
    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)

    loop = asyncio.get_running_loop()
    message = await loop.run_in_executor(
        None,
        functools.partial(
            client.messages.create,
            to=to_phone,
            from_=settings.TWILIO_FROM_NUMBER,
            body=body,
        ),
    )

    return message.sid
