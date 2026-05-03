"""Resend outbound email client — idempotent via (alert_id, template_key) check.

Resend calls are infrequent (one per alert escalation) and fast (<300 ms typical),
so the sync SDK is called directly rather than wrapped in run_in_executor.
The caller owns audit logging; this module only handles the send + idempotency record.
"""

from __future__ import annotations

from uuid import UUID

import resend
from sqlalchemy import select

from src.config.settings import settings
from src.db.models import EmailSend
from src.db.session import get_tenant_session


async def send_email(
    tenant_id: UUID,
    to_email: str,
    subject: str,
    body_html: str,
    body_text: str,
    *,
    alert_id: UUID,
    template_key: str,
) -> str | None:
    """Send email via Resend. Returns message ID or None if already sent.

    The idempotency key is (alert_id, template_key). If email_sends already
    has a row for that pair the Resend API is not called and None is returned.

    Args:
        tenant_id: UUID of the owning tenant.
        to_email: Recipient email address.
        subject: Email subject line.
        body_html: HTML email body.
        body_text: Plain-text email body.
        alert_id: UUID of the associated agent_alert row.
        template_key: Template identifier — forms the idempotency key with alert_id.

    Returns:
        Resend message ID string on first send, None on idempotent no-op.
    """
    # Idempotency check — close session before the blocking executor call so
    # asyncpg does not hold the connection open during the thread-pool wait.
    async with get_tenant_session(tenant_id) as session:
        existing = await session.execute(
            select(EmailSend).where(
                EmailSend.alert_id == alert_id,
                EmailSend.template_key == template_key,
            )
        )
        if existing.scalar_one_or_none() is not None:
            return None

    resend.api_key = settings.RESEND_API_KEY
    response = resend.Emails.send(
        {
            "from": settings.RESEND_FROM_EMAIL,
            "to": [to_email],
            "subject": subject,
            "html": body_html,
            "text": body_text,
        }
    )
    message_id: str = response["id"]

    async with get_tenant_session(tenant_id) as session:
        session.add(
            EmailSend(
                tenant_id=tenant_id,
                alert_id=alert_id,
                template_key=template_key,
                resend_message_id=message_id,
                to_email=to_email,
            )
        )

    return message_id
