"""send_recruiter_email node — send recruiter notification via Resend.

Spec references:
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.
  - CLAUDE.md hard rule #1: all DB access via get_tenant_session.
  - nodes-builder contract: never raises; on error returns dict with error_message set.

Template key precedence: state["recruiter_email_template_key"] → alert-type default.
Idempotency is enforced by send_email() via the email_sends table.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import text

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session
from src.email.resend_client import send_email
from src.email.templates import render_by_key

_PLACEMENT_QUERY = text(
    "SELECT candidate_name, client_name FROM placements WHERE id = :pid AND tenant_id = :tid"
)

_ALERT_TYPE_TO_TEMPLATE: dict[str, str] = {
    "A1": "consecutive_miss_recruiter",
    "A2": "consecutive_miss_recruiter",
    "B": "consecutive_miss_recruiter",
    "C_REG": "agent_ended_placement_recruiter",
    "C_OT": "agent_ended_placement_recruiter",
    "C_TOTAL": "agent_ended_placement_recruiter",
    "C_VARIANCE": "agent_ended_placement_recruiter",
}


async def _fetch_placement_names(
    session: Any, placement_id: UUID | None, tenant_id: UUID
) -> tuple[str, str]:
    if not placement_id:
        return "Employee", ""
    row = (
        await session.execute(
            _PLACEMENT_QUERY, {"pid": str(placement_id), "tid": str(tenant_id)}
        )
    ).fetchone()
    if row is None:
        return "Employee", ""
    return row.candidate_name or "Employee", row.client_name or ""


async def send_recruiter_email(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Render a recruiter email from templates and dispatch via Resend.

    Reads recruiter_email_address from state; returns an error dict immediately
    if absent.  Queries the placement for rendering variables, renders the
    appropriate template (per-tenant DB override or in-code default), sends via
    Resend (idempotent), and writes one audit event.  Never raises.

    Args:
        state: Current graph state. Must contain alert_id and tenant_id.

    Returns:
        State patch dict. On success: current_node, error_message=None.
        On failure: error_message set, current_node set.
    """
    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]

    try:
        email_address: str | None = state.get("recruiter_email_address")
        if not email_address:
            return {
                "error_message": "No recruiter email address",
                "current_node": "send_recruiter_email",
            }

        placement_id: UUID | None = state.get("placement_id")
        period_end: date | None = state.get("period_end_date")
        alert_type: str = state.get("alert_type") or ""
        template_key: str = (
            state.get("recruiter_email_template_key")
            or _ALERT_TYPE_TO_TEMPLATE.get(alert_type, "consecutive_miss_recruiter")
        )

        async with get_tenant_session(tenant_id) as session:
            candidate_name, client_name = await _fetch_placement_names(
                session, placement_id, tenant_id
            )
            rendered = await render_by_key(
                session, tenant_id, template_key,
                candidate_name=candidate_name,
                client_name=client_name,
                period_end=period_end or date.today(),
            )
            await write_audit_event(
                session, tenant_id, alert_id,
                event_type="node.send_recruiter_email",
                metadata={
                    "to": email_address,
                    "template_key": template_key,
                    "outcome": "sending",
                },
            )

        await send_email(
            tenant_id, email_address,
            rendered.subject, rendered.body_html, rendered.body_text,
            alert_id=alert_id, template_key=template_key,
        )

        return {"current_node": "send_recruiter_email", "error_message": None}

    except Exception as exc:  # noqa: BLE001
        return {"error_message": str(exc), "current_node": "send_recruiter_email"}
