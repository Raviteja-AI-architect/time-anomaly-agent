"""verify_write node — required successor for every Bullhorn ATS write.

Spec references:
  - CLAUDE.md hard rule #4: "Every Bullhorn write is ... followed by verify_write."
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.

Success criteria (BH1 response shapes):
  - Response contains ``changedEntityId`` — standard mutation response.
  - Response contains ``id`` — some BH1 endpoints return this shape instead.

Failure criteria:
  - bullhorn_write_result is None or absent from state entirely.
  - Response contains ``errorCode`` or ``errorMessage``.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session


async def verify_write(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Inspect bullhorn_write_result and confirm the BH1 write succeeded.

    Writes one audit event on success.  Never raises.

    Args:
        state: Current graph state.  Must contain ``bullhorn_write_result``,
               ``alert_id``, and ``tenant_id``.

    Returns:
        A dict of state updates.  On success contains current_node='verify_write'
        and error_message=None.  On any failure contains error_message (non-None)
        and current_node='verify_write'.
    """
    result: dict[str, Any] | None = state.get("bullhorn_write_result")

    if result is None:
        return {
            "error_message": "No write result to verify",
            "current_node": "verify_write",
        }

    error_code = result.get("errorCode")
    error_msg = result.get("errorMessage")
    if error_code or error_msg:
        detail = error_code or error_msg
        return {
            "error_message": f"BH write failed: {detail}",
            "current_node": "verify_write",
        }

    if not (result.get("changedEntityId") or result.get("id")):
        return {
            "error_message": "BH write result contained no entity identifier",
            "current_node": "verify_write",
        }

    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]

    try:
        async with get_tenant_session(tenant_id) as session:
            await write_audit_event(
                session=session,
                tenant_id=tenant_id,
                alert_id=alert_id,
                event_type="node.verify_write",
                metadata={
                    "changed_entity_id": result.get("changedEntityId") or result.get("id"),
                },
            )
        return {
            "current_node": "verify_write",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "verify_write",
        }
