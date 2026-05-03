"""Email body templates — HTML and plain-text variants with per-tenant DB overrides.

Template lookup order:
  1. Active tenant-specific row in message_templates
  2. Active platform default row (tenant_id IS NULL)
  3. In-code fallback (Python constants — used when DB has no matching row)

All public functions are async because they may query the DB.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import MessageTemplate


@dataclasses.dataclass(frozen=True)
class RenderedEmail:
    subject: str
    body_html: str
    body_text: str


# ---------------------------------------------------------------------------
# In-code default templates
# ---------------------------------------------------------------------------

_DEFAULTS: dict[str, dict[str, str]] = {
    "consecutive_miss_recruiter": {
        "subject": "Action Required: {candidate_name} has multiple missing timesheets",
        "body_text": (
            "Hi,\n\n"
            "{candidate_name} at {client_name} has missed multiple timesheet submissions. "
            "The most recent period ended {period_end}.\n\n"
            "Please follow up with the employee directly.\n\n"
            "— Time Anomaly Agent"
        ),
        "body_html": (
            "<p>Hi,</p>"
            "<p><strong>{candidate_name}</strong> at <strong>{client_name}</strong> has missed "
            "multiple timesheet submissions. "
            "The most recent period ended <strong>{period_end}</strong>.</p>"
            "<p>Please follow up with the employee directly.</p>"
            "<p>— Time Anomaly Agent</p>"
        ),
    },
    "consecutive_miss_employee": {
        "subject": "Action Required: Multiple missing timesheets for {candidate_name}",
        "body_text": (
            "Hi {candidate_name},\n\n"
            "You have multiple missing timesheet submissions at {client_name}. "
            "The most recent period ended {period_end}.\n\n"
            "Please submit your timesheets as soon as possible.\n\n"
            "— Time Anomaly Agent"
        ),
        "body_html": (
            "<p>Hi <strong>{candidate_name}</strong>,</p>"
            "<p>You have multiple missing timesheet submissions at "
            "<strong>{client_name}</strong>. "
            "The most recent period ended <strong>{period_end}</strong>.</p>"
            "<p>Please submit your timesheets as soon as possible.</p>"
            "<p>— Time Anomaly Agent</p>"
        ),
    },
    "agent_ended_placement_recruiter": {
        "subject": "Placement Ended: {candidate_name} at {client_name}",
        "body_text": (
            "Hi,\n\n"
            "The placement for {candidate_name} at {client_name} has been automatically "
            "ended by the Time Anomaly Agent due to no timesheet activity. "
            "The last period was week ending {period_end}.\n\n"
            "Please review and take any necessary follow-up action.\n\n"
            "— Time Anomaly Agent"
        ),
        "body_html": (
            "<p>Hi,</p>"
            "<p>The placement for <strong>{candidate_name}</strong> at "
            "<strong>{client_name}</strong> has been automatically ended by the "
            "Time Anomaly Agent due to no timesheet activity. "
            "The last period was week ending <strong>{period_end}</strong>.</p>"
            "<p>Please review and take any necessary follow-up action.</p>"
            "<p>— Time Anomaly Agent</p>"
        ),
    },
    "contact_candidate_to_end_placement": {
        "subject": "Your assignment at {client_name} — action required",
        "body_text": (
            "Hi {candidate_name},\n\n"
            "We have not received your timesheet for the period ending {period_end} at "
            "{client_name}. If your assignment has ended, please let us know your last "
            "day so we can update our records.\n\n"
            "— Time Anomaly Agent"
        ),
        "body_html": (
            "<p>Hi <strong>{candidate_name}</strong>,</p>"
            "<p>We have not received your timesheet for the period ending "
            "<strong>{period_end}</strong> at <strong>{client_name}</strong>. "
            "If your assignment has ended, please let us know your last day so we "
            "can update our records.</p>"
            "<p>— Time Anomaly Agent</p>"
        ),
    },
    "biz_outreach_request_recruiter": {
        "subject": "Escalation: {candidate_name} timesheet issue requires your attention",
        "body_text": (
            "Hi,\n\n"
            "Automated outreach to {candidate_name} at {client_name} has been exhausted "
            "without resolution for the period ending {period_end}.\n\n"
            "This alert has been escalated to the HITL dashboard for your review. "
            "Please log in to take action.\n\n"
            "— Time Anomaly Agent"
        ),
        "body_html": (
            "<p>Hi,</p>"
            "<p>Automated outreach to <strong>{candidate_name}</strong> at "
            "<strong>{client_name}</strong> has been exhausted without resolution "
            "for the period ending <strong>{period_end}</strong>.</p>"
            "<p>This alert has been escalated to the HITL dashboard for your review. "
            "Please log in to take action.</p>"
            "<p>— Time Anomaly Agent</p>"
        ),
    },
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _load_template(
    session: AsyncSession,
    tenant_id: UUID,
    template_key: str,
    language: str = "en",
) -> MessageTemplate | None:
    """Return best-match template row: tenant-specific first, platform default second.

    RLS USING clause allows both tenant rows and NULL-tenant platform defaults through.
    Ordering by (tenant_id IS NULL) puts tenant-specific rows first (FALSE < TRUE).
    """
    stmt = (
        select(MessageTemplate)
        .where(
            MessageTemplate.template_key == template_key,
            MessageTemplate.language == language,
            MessageTemplate.is_active.is_(True),
        )
        .order_by(MessageTemplate.tenant_id.is_(None))
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


def _render(
    row: MessageTemplate | None,
    template_key: str,
    variables: dict,
) -> RenderedEmail:
    """Render a RenderedEmail from a DB row with per-field fallback to in-code defaults."""
    code = _DEFAULTS[template_key]
    subject = (row.subject.format(**variables) if row and row.subject
               else code["subject"].format(**variables))
    body_html = (row.body_html.format(**variables) if row and row.body_html
                 else code["body_html"].format(**variables))
    body_text = (row.body_text.format(**variables) if row and row.body_text
                 else code["body_text"].format(**variables))
    return RenderedEmail(subject=subject, body_html=body_html, body_text=body_text)


async def _render_template(
    session: AsyncSession,
    tenant_id: UUID,
    template_key: str,
    variables: dict,
) -> RenderedEmail:
    row = await _load_template(session, tenant_id, template_key)
    return _render(row, template_key, variables)


# ---------------------------------------------------------------------------
# Public template functions
# ---------------------------------------------------------------------------


async def consecutive_miss_recruiter(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    candidate_name: str,
    client_name: str,
    period_end: date,
) -> RenderedEmail:
    return await _render_template(
        session, tenant_id, "consecutive_miss_recruiter",
        {"candidate_name": candidate_name, "client_name": client_name,
         "period_end": period_end.strftime("%m/%d/%Y")},
    )


async def consecutive_miss_employee(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    candidate_name: str,
    client_name: str,
    period_end: date,
) -> RenderedEmail:
    return await _render_template(
        session, tenant_id, "consecutive_miss_employee",
        {"candidate_name": candidate_name, "client_name": client_name,
         "period_end": period_end.strftime("%m/%d/%Y")},
    )


async def agent_ended_placement_recruiter(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    candidate_name: str,
    client_name: str,
    period_end: date,
) -> RenderedEmail:
    return await _render_template(
        session, tenant_id, "agent_ended_placement_recruiter",
        {"candidate_name": candidate_name, "client_name": client_name,
         "period_end": period_end.strftime("%m/%d/%Y")},
    )


async def contact_candidate_to_end_placement(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    candidate_name: str,
    client_name: str,
    period_end: date,
) -> RenderedEmail:
    return await _render_template(
        session, tenant_id, "contact_candidate_to_end_placement",
        {"candidate_name": candidate_name, "client_name": client_name,
         "period_end": period_end.strftime("%m/%d/%Y")},
    )


async def biz_outreach_request_recruiter(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    candidate_name: str,
    client_name: str,
    period_end: date,
) -> RenderedEmail:
    return await _render_template(
        session, tenant_id, "biz_outreach_request_recruiter",
        {"candidate_name": candidate_name, "client_name": client_name,
         "period_end": period_end.strftime("%m/%d/%Y")},
    )


async def render_by_key(
    session: AsyncSession,
    tenant_id: UUID,
    template_key: str,
    *,
    candidate_name: str,
    client_name: str,
    period_end: date,
) -> RenderedEmail:
    """Render any template by key — used by nodes that determine key at runtime."""
    return await _render_template(
        session, tenant_id, template_key,
        {"candidate_name": candidate_name, "client_name": client_name,
         "period_end": period_end.strftime("%m/%d/%Y")},
    )
