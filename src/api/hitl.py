"""FastAPI router: HITL Dashboard alert management endpoints.

Endpoints:
  GET  /api/v1/alerts               — paginated alert queue
  GET  /api/v1/alerts/{id}          — full alert detail
  POST /api/v1/alerts/{id}/confirm-bte-action — human confirms BTE action
  POST /api/v1/alerts/{id}/resolve  — human resolves alert
  GET  /api/v1/alerts/{id}/bte-deeplink — pre-filled BTE URL

All endpoints are JWT-scoped: the tenant_id from the JWT token is used as
the RLS context, so users only see their own tenant's data.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import CurrentUser, get_current_user, require_role
from src.db.session import get_tenant_session

router = APIRouter(prefix="/api/v1", tags=["hitl"])

# ---------------------------------------------------------------------------
# SQL
# ---------------------------------------------------------------------------

_COUNT_ALERTS = (
    "SELECT COUNT(*) FROM agent_alerts aa"
    " JOIN placements p ON p.id = aa.placement_id"
)

_LIST_ALERTS = (
    "SELECT aa.id, aa.alert_type, aa.severity, aa.state,"
    " aa.pay_period_start, aa.pay_period_end, aa.detected_at,"
    " p.candidate_name"
    " FROM agent_alerts aa"
    " JOIN placements p ON p.id = aa.placement_id"
)

_GET_DETAIL = text(
    """
    SELECT
        aa.id, aa.alert_type, aa.severity, aa.state, aa.resolution,
        aa.pay_period_start, aa.pay_period_end, aa.detected_at,
        aa.outreach_sent_at, aa.escalated_at, aa.resolved_at,
        aa.trigger_context, aa.langgraph_thread_id, aa.placement_id,
        p.candidate_name, p.job_title, p.client_name, p.bullhorn_id
    FROM agent_alerts aa
    JOIN placements p ON p.id = aa.placement_id
    WHERE aa.id = :alert_id
    """
)

_GET_SMS = text(
    """
    SELECT id, phone_number, conversation_state, turns
    FROM sms_conversations
    WHERE alert_id = :alert_id
    LIMIT 1
    """
)

_GET_EVENTS = text(
    """
    SELECT id, event_type, actor_type, actor_id, metadata, created_at
    FROM agent_alert_events
    WHERE alert_id = :alert_id
    ORDER BY created_at DESC
    LIMIT 200
    """
)

_UPDATE_ALERT_STATE = text(
    """
    UPDATE agent_alerts
    SET state = :new_state, updated_at = now()
    WHERE id = :alert_id
    """
)

_RESOLVE_ALERT = text(
    """
    UPDATE agent_alerts
    SET state = 'CLOSED',
        resolution = :resolution,
        resolved_at = now(),
        updated_at = now()
    WHERE id = :alert_id
    RETURNING alert_type, pay_period_end, placement_id
    """
)

_GET_PLACEMENT_BH_ID = text(
    "SELECT bullhorn_id FROM placements WHERE id = :placement_id"
)

_INSERT_EXCEPTION = text(
    """
    INSERT INTO exception_registry
        (tenant_id, alert_type, entity_type, entity_id, scope,
         period_end_date, notes, created_by)
    VALUES
        (:tenant_id, :alert_type, 'placement', :entity_id, :scope,
         :period_end_date, :notes, :created_by)
    """
)

_INSERT_HUMAN_EVENT = text(
    """
    INSERT INTO agent_alert_events
        (alert_id, tenant_id, event_type, actor_type, actor_id, metadata)
    VALUES
        (:alert_id, :tenant_id, :event_type, 'human', :actor_id, :metadata)
    """
)

_GET_DEEPLINK_ROW = text(
    """
    SELECT p.bullhorn_id, aa.pay_period_end
    FROM agent_alerts aa
    JOIN placements p ON p.id = aa.placement_id
    WHERE aa.id = :alert_id
    """
)

# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class AlertSummary(BaseModel):
    id: str
    alert_type: str
    severity: str
    state: str
    candidate_name: str
    pay_period_start: str | None
    pay_period_end: str
    detected_at: str
    age_hours: float


class AlertPage(BaseModel):
    items: list[AlertSummary]
    total: int
    page: int
    page_size: int
    pages: int


class SmsTurn(BaseModel):
    role: str
    body: str
    sent_at: str


class SmsConversationDetail(BaseModel):
    id: str
    phone_number: str
    conversation_state: str
    turns: list[SmsTurn]


class EventRecord(BaseModel):
    id: str
    event_type: str
    actor_type: str
    actor_id: str
    metadata: dict[str, Any] | None
    created_at: str


class AlertDetail(BaseModel):
    id: str
    alert_type: str
    severity: str
    state: str
    resolution: str | None
    candidate_name: str
    job_title: str | None
    client_name: str | None
    pay_period_start: str | None
    pay_period_end: str
    detected_at: str
    outreach_sent_at: str | None
    escalated_at: str | None
    resolved_at: str | None
    trigger_context: dict[str, Any]
    hitl_recommended_action: str | None
    hitl_deeplink_url: str | None
    sms_conversation: SmsConversationDetail | None
    events: list[EventRecord]


class ConfirmBteRequest(BaseModel):
    action: Literal["marked_dnw", "reversed_dnw"]


class ConfirmBteResponse(BaseModel):
    alert_id: str
    new_state: str
    action: str


class ResolveRequest(BaseModel):
    resolution: Literal["MANUALLY_RESOLVED", "PERMANENT_EXCEPTION", "CYCLE_EXCEPTION"]
    note: str = ""


class ResolveResponse(BaseModel):
    alert_id: str
    resolution: str
    state: str = "CLOSED"


class BteDeeplink(BaseModel):
    url: str
    assignment_no: str
    week_ending: str


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _write_human_event(
    session: AsyncSession,
    tenant_id: UUID,
    alert_id: UUID,
    event_type: str,
    actor_id: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        _INSERT_HUMAN_EVENT,
        {
            "alert_id": str(alert_id),
            "tenant_id": str(tenant_id),
            "event_type": event_type,
            "actor_id": actor_id,
            "metadata": json.dumps(metadata) if metadata is not None else None,
        },
    )


def _dt_iso(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def _date_iso(val: Any) -> str | None:
    if val is None:
        return None
    return str(val)


def _parse_json(val: Any) -> Any:
    """Return a dict from a value that may be a JSON string or already a dict."""
    if val is None:
        return {}
    if isinstance(val, str):
        try:
            return json.loads(val)
        except (json.JSONDecodeError, TypeError):
            return {}
    return val


def _age_hours(detected_at: Any) -> float:
    if detected_at is None:
        return 0.0
    if not isinstance(detected_at, datetime):
        return 0.0
    tz = detected_at.tzinfo or timezone.utc
    return (datetime.now(tz) - detected_at).total_seconds() / 3600


# ---------------------------------------------------------------------------
# GET /api/v1/alerts
# ---------------------------------------------------------------------------


@router.get("/alerts", response_model=AlertPage)
async def list_alerts(
    state: str | None = None,
    severity: str | None = None,
    assigned_to_me: bool = False,  # noqa: ARG001 — reserved for future assignment support
    page: int = 1,
    page_size: int = 25,
    user: CurrentUser = Depends(get_current_user),
) -> AlertPage:
    tenant_id = UUID(user.tenant_id)
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    offset = (page - 1) * page_size

    filters: list[str] = []
    params: dict[str, Any] = {"page_size": page_size, "offset": offset}
    if state:
        filters.append("aa.state = :state")
        params["state"] = state
    if severity:
        filters.append("aa.severity = :severity")
        params["severity"] = severity

    where = (" WHERE " + " AND ".join(filters)) if filters else ""
    count_sql = text(_COUNT_ALERTS + where)
    list_sql = text(
        _LIST_ALERTS + where + " ORDER BY aa.detected_at DESC LIMIT :page_size OFFSET :offset"
    )

    async with get_tenant_session(tenant_id) as session:
        total: int = (await session.execute(count_sql, params)).scalar() or 0
        rows = (await session.execute(list_sql, params)).fetchall()

    items = [
        AlertSummary(
            id=str(r.id),
            alert_type=r.alert_type,
            severity=r.severity,
            state=r.state,
            candidate_name=r.candidate_name,
            pay_period_start=_date_iso(r.pay_period_start),
            pay_period_end=_date_iso(r.pay_period_end),
            detected_at=_dt_iso(r.detected_at),
            age_hours=_age_hours(r.detected_at),
        )
        for r in rows
    ]

    pages = max(1, (total + page_size - 1) // page_size)
    return AlertPage(items=items, total=total, page=page, page_size=page_size, pages=pages)


# ---------------------------------------------------------------------------
# GET /api/v1/alerts/{alert_id}
# ---------------------------------------------------------------------------


@router.get("/alerts/{alert_id}", response_model=AlertDetail)
async def get_alert(
    alert_id: UUID,
    user: CurrentUser = Depends(get_current_user),
) -> AlertDetail:
    tenant_id = UUID(user.tenant_id)

    async with get_tenant_session(tenant_id) as session:
        detail_row = (
            await session.execute(_GET_DETAIL, {"alert_id": str(alert_id)})
        ).fetchone()

        if detail_row is None:
            raise HTTPException(status_code=404, detail="Alert not found")

        sms_row = (
            await session.execute(_GET_SMS, {"alert_id": str(alert_id)})
        ).fetchone()

        event_rows = (
            await session.execute(_GET_EVENTS, {"alert_id": str(alert_id)})
        ).fetchall()

    events = [
        EventRecord(
            id=str(e.id),
            event_type=e.event_type,
            actor_type=e.actor_type,
            actor_id=e.actor_id,
            metadata=_parse_json(e.metadata),
            created_at=_dt_iso(e.created_at),
        )
        for e in event_rows
    ]

    hitl_event = next(
        (
            e for e in events
            if e.event_type in ("node.request_human_dnw", "node.request_human_reverse_dnw")
            and e.metadata
            and e.metadata.get("hitl_recommended_action")
        ),
        None,
    )
    hitl_recommended = hitl_event.metadata.get("hitl_recommended_action") if hitl_event else None
    hitl_deeplink = hitl_event.metadata.get("hitl_deeplink_url") if hitl_event else None

    sms_detail: SmsConversationDetail | None = None
    if sms_row is not None:
        raw_turns = sms_row.turns if isinstance(sms_row.turns, list) else _parse_json(sms_row.turns)
        turns = [
            SmsTurn(
                role=t.get("role", "agent"),
                body=t.get("body", ""),
                sent_at=t.get("sent_at", ""),
            )
            for t in (raw_turns or [])
        ]
        sms_detail = SmsConversationDetail(
            id=str(sms_row.id),
            phone_number=sms_row.phone_number,
            conversation_state=sms_row.conversation_state,
            turns=turns,
        )

    return AlertDetail(
        id=str(detail_row.id),
        alert_type=detail_row.alert_type,
        severity=detail_row.severity,
        state=detail_row.state,
        resolution=detail_row.resolution,
        candidate_name=detail_row.candidate_name,
        job_title=detail_row.job_title,
        client_name=detail_row.client_name,
        pay_period_start=_date_iso(detail_row.pay_period_start),
        pay_period_end=_date_iso(detail_row.pay_period_end),
        detected_at=_dt_iso(detail_row.detected_at),
        outreach_sent_at=_dt_iso(detail_row.outreach_sent_at),
        escalated_at=_dt_iso(detail_row.escalated_at),
        resolved_at=_dt_iso(detail_row.resolved_at),
        trigger_context=_parse_json(detail_row.trigger_context),
        hitl_recommended_action=hitl_recommended,
        hitl_deeplink_url=hitl_deeplink,
        sms_conversation=sms_detail,
        events=events,
    )


# ---------------------------------------------------------------------------
# POST /api/v1/alerts/{alert_id}/confirm-bte-action
# ---------------------------------------------------------------------------


@router.post("/alerts/{alert_id}/confirm-bte-action", response_model=ConfirmBteResponse)
async def confirm_bte_action(
    alert_id: UUID,
    body: ConfirmBteRequest,
    user: CurrentUser = Depends(require_role("manager", "admin")),
) -> ConfirmBteResponse:
    """Record that a human has completed the BTE action and resume the graph."""
    tenant_id = UUID(user.tenant_id)
    new_state = "AGENT_PROCESSING"
    event_type = f"hitl.bte_{body.action}"

    async with get_tenant_session(tenant_id) as session:
        await session.execute(
            _UPDATE_ALERT_STATE,
            {"new_state": new_state, "alert_id": str(alert_id)},
        )
        await _write_human_event(
            session,
            tenant_id,
            alert_id,
            event_type=event_type,
            actor_id=user.user_id,
            metadata={"action": body.action, "confirmed_by": user.user_id},
        )

    return ConfirmBteResponse(
        alert_id=str(alert_id),
        new_state=new_state,
        action=body.action,
    )


# ---------------------------------------------------------------------------
# POST /api/v1/alerts/{alert_id}/resolve
# ---------------------------------------------------------------------------


@router.post("/alerts/{alert_id}/resolve", response_model=ResolveResponse)
async def resolve_alert(
    alert_id: UUID,
    body: ResolveRequest,
    user: CurrentUser = Depends(require_role("manager", "admin")),
) -> ResolveResponse:
    """Close the alert with a human-chosen resolution. Writes to exception_registry for exception types."""
    tenant_id = UUID(user.tenant_id)
    is_exception = body.resolution in ("PERMANENT_EXCEPTION", "CYCLE_EXCEPTION")

    async with get_tenant_session(tenant_id) as session:
        returning = (
            await session.execute(
                _RESOLVE_ALERT,
                {"resolution": body.resolution, "alert_id": str(alert_id)},
            )
        ).fetchone()

        if returning is not None and is_exception:
            alert_type = returning.alert_type
            pay_period_end = returning.pay_period_end
            placement_id = returning.placement_id

            bh_row = (
                await session.execute(
                    _GET_PLACEMENT_BH_ID, {"placement_id": str(placement_id)}
                )
            ).fetchone()
            entity_id = bh_row.bullhorn_id if bh_row else str(placement_id)

            scope = "PERMANENT" if body.resolution == "PERMANENT_EXCEPTION" else "CYCLE"
            await session.execute(
                _INSERT_EXCEPTION,
                {
                    "tenant_id": str(tenant_id),
                    "alert_type": alert_type,
                    "entity_id": entity_id,
                    "scope": scope,
                    "period_end_date": pay_period_end if scope == "CYCLE" else None,
                    "notes": body.note or None,
                    "created_by": user.user_id,
                },
            )

        await _write_human_event(
            session,
            tenant_id,
            alert_id,
            event_type="hitl.alert_resolved",
            actor_id=user.user_id,
            metadata={
                "resolution": body.resolution,
                "note": body.note,
                "resolved_by": user.user_id,
            },
        )

    return ResolveResponse(alert_id=str(alert_id), resolution=body.resolution)


# ---------------------------------------------------------------------------
# GET /api/v1/alerts/{alert_id}/bte-deeplink
# ---------------------------------------------------------------------------


@router.get("/alerts/{alert_id}/bte-deeplink", response_model=BteDeeplink)
async def bte_deeplink(
    alert_id: UUID,
    user: CurrentUser = Depends(get_current_user),
) -> BteDeeplink:
    """Return a pre-filled BTE (mypeoplenet.com) URL for the given alert."""
    tenant_id = UUID(user.tenant_id)

    async with get_tenant_session(tenant_id) as session:
        row = (
            await session.execute(_GET_DEEPLINK_ROW, {"alert_id": str(alert_id)})
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Alert not found")

    week_ending = str(row.pay_period_end)
    url = (
        f"https://www.mypeoplenet.com/TimeMgmt/Approval.aspx"
        f"?AssignmentNo={row.bullhorn_id}&WeekEnding={week_ending}"
    )
    return BteDeeplink(url=url, assignment_no=row.bullhorn_id, week_ending=week_ending)
