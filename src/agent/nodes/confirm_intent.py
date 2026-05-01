"""confirm_intent node — required predecessor for every Bullhorn ATS write.

Spec references:
  - CLAUDE.md hard rule #4: "Every Bullhorn write is preceded by confirm_intent."
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.

Short-circuit behaviour: if state already carries an error_message this node sets
confirm_intent_confirmed=False, propagates the error, and skips the DB entirely.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session


async def confirm_intent(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Gate node that must precede every Bullhorn write.

    Sets confirm_intent_confirmed=True in state so downstream write nodes can
    assert the gate was passed.  Writes one audit event.  Never raises.

    Args:
        state: Current graph state.  Must contain ``alert_id`` and ``tenant_id``.

    Returns:
        A dict of state updates.  On success contains confirm_intent_confirmed=True,
        current_node='confirm_intent', and error_message=None.  If a prior
        error_message is present the dict contains confirm_intent_confirmed=False
        and propagates the existing error without opening a DB session.  On any
        unexpected failure the dict contains error_message (non-None) and
        current_node='confirm_intent'.
    """
    prior_error: str | None = state.get("error_message")
    if prior_error:
        return {
            "confirm_intent_confirmed": False,
            "error_message": prior_error,
            "current_node": "confirm_intent",
        }

    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]

    try:
        async with get_tenant_session(tenant_id) as session:
            await write_audit_event(
                session=session,
                tenant_id=tenant_id,
                alert_id=alert_id,
                event_type="node.confirm_intent",
            )
        return {
            "confirm_intent_confirmed": True,
            "current_node": "confirm_intent",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "confirm_intent_confirmed": False,
            "error_message": str(exc),
            "current_node": "confirm_intent",
        }
