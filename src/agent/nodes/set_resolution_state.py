"""set_resolution_state node — maps the path taken through the graph to a
terminal resolution value before close_alert persists it.

Spec references:
  - CLAUDE.md Phase 4 known issues item #1: insert this node between
    verify_write and close_alert so close_alert never receives 'AGENT_PROCESSING'.
  - CLAUDE.md hard rule #5: every graph node writes an agent_alert_events row.
  - docs/prompts.md Phase 4 §8.

Resolution priority (highest wins):
  1. alert_state already in {PERMANENT_EXCEPTION, CYCLE_EXCEPTION} → pass through
  2. employee_reply_choice == '1'                                   → EMPLOYEE_CORRECTED
  3. pending_bh_action is not None                                  → AGENT_AUTO_RESOLVED
  4. hitl_queued_at is not None AND employee_reply_choice == '2'    → AGENT_AUTO_RESOLVED
  5. hitl_queued_at is not None                                     → MANUALLY_RESOLVED
  6. fallback                                                        → MANUALLY_RESOLVED
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session

_PASSTHROUGH_STATES = frozenset({"PERMANENT_EXCEPTION", "CYCLE_EXCEPTION"})


def _determine_resolution(state: TimeAnomalyAlertState) -> str:
    """Pure lookup — no I/O. Returns the terminal resolution string."""
    # Priority 1: already a terminal exception state — pass through unchanged
    if state.get("alert_state") in _PASSTHROUGH_STATES:
        return state["alert_state"]

    # Priority 2: employee acknowledged and corrected (will submit)
    if state.get("employee_reply_choice") == "1":
        return "EMPLOYEE_CORRECTED"

    # Priority 2b: employee confirmed already submitted
    if state.get("employee_reply_choice") == "2":
        return "EMPLOYEE_CORRECTED"

    # Priority 3: agent completed a BH write
    if state.get("pending_bh_action") is not None:
        return "AGENT_AUTO_RESOLVED"

    # Priority 4: HITL DNW confirmed by employee (reply choice 2)
    if state.get("hitl_queued_at") is not None and state.get("employee_reply_choice") == "2":
        return "AGENT_AUTO_RESOLVED"

    # Priority 5: HITL was queued (human resolved it manually)
    if state.get("hitl_queued_at") is not None:
        return "MANUALLY_RESOLVED"

    # Priority 6: safe fallback
    return "MANUALLY_RESOLVED"


async def set_resolution_state(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Determine and set the terminal resolution state before close_alert runs.

    Reads pending_bh_action, employee_reply_choice, hitl_queued_at, and
    alert_state from the incoming state; resolves to one of:
      EMPLOYEE_CORRECTED | AGENT_AUTO_RESOLVED | MANUALLY_RESOLVED |
      PERMANENT_EXCEPTION | CYCLE_EXCEPTION

    Args:
        state: Current graph state. Must contain alert_id and tenant_id.

    Returns:
        A dict of state updates. On success: alert_state set to the resolved
        value, current_node='set_resolution_state', error_message=None.
        On any failure: error_message set, never raises.
    """
    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]

    try:
        resolution = _determine_resolution(state)

        async with get_tenant_session(tenant_id) as session:
            await write_audit_event(
                session,
                tenant_id,
                alert_id,
                event_type="node.set_resolution_state",
                metadata={"resolved_to": resolution},
            )

        return {
            "alert_state": resolution,
            "current_node": "set_resolution_state",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "set_resolution_state",
        }
