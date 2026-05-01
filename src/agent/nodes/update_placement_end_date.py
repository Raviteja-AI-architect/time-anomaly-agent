"""LangGraph node: update_placement_end_date

Stub BH write node. Updates the placement end date via the Bullhorn ATS REST API.

Hard rules (CLAUDE.md):
- new_placement_end_date must be present in state (checked before confirm_intent gate).
- Must check confirm_intent_confirmed == True before any BH call.
- Must write one agent_alert_events row before returning.
- Must never raise — exceptions are returned as error_message.
- Must be preceded by confirm_intent and followed by verify_write in the graph.

TODO(gateway-builder: Phase 4): replace session.execute stub with real BullhornATS call.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session


async def update_placement_end_date(state: TimeAnomalyAlertState) -> dict[str, Any]:
    if state.get("new_placement_end_date") is None:
        return {
            "error_message": "new_placement_end_date is required",
            "current_node": "update_placement_end_date",
        }
    if state.get("confirm_intent_confirmed") is not True:
        return {
            "error_message": "confirm_intent required before BH write",
            "current_node": "update_placement_end_date",
        }
    try:
        async with get_tenant_session(state["tenant_id"]) as session:
            # Stub BH call — TODO(gateway-builder: Phase 4): replace with real BullhornATS call
            await session.execute(text("SELECT 1"))
            bh_result = {
                "changedEntityId": str(state["placement_id"]),
                "outcome": "end_date_updated_stub",
            }
            await write_audit_event(
                session,
                state["tenant_id"],
                state["alert_id"],
                event_type="node.update_placement_end_date",
                metadata=bh_result,
            )
            return {
                "bullhorn_write_result": bh_result,
                "alert_state": "AGENT_PROCESSING",
                "current_node": "update_placement_end_date",
                "error_message": None,
            }
    except Exception as exc:
        return {"error_message": str(exc), "current_node": "update_placement_end_date"}
