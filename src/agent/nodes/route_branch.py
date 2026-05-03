"""route_branch — conditional edge function for the TimeAnomaly state machine.

This is a router, NOT a state node: it returns a string naming the next node
rather than a dict of state updates, and it writes no audit event (routers are
pure reads of state that LangGraph uses to resolve conditional edges).

Employee reply choices (set by parse_reply):
  '1' — "will submit"        → notify recruiter, close
  '2' — "already submitted"  → close alert (timesheet expected soon)
  '3' — "not active"         → HITL: human must mark DNW in BTE
  '4' — other/unrecognized   → full HITL escalation

Any error in state routes to escalation so the alert is never silently dropped.
"""

from __future__ import annotations

from src.agent.state import TimeAnomalyAlertState

# Maps reply choice → next node name in the graph.
_CHOICE_ROUTES: dict[str, str] = {
    "1": "send_recruiter_email",
    "2": "set_resolution_state",
    "3": "request_human_dnw",
    "4": "escalate_to_hitl_full",
}


def route_branch(state: TimeAnomalyAlertState) -> str:
    """Return the name of the next node based on employee_reply_choice.

    Called as a LangGraph conditional edge; must be deterministic and never raise.
    """
    if state.get("error_message"):
        return "escalate_to_hitl_full"

    choice = state.get("employee_reply_choice") or "4"
    return _CHOICE_ROUTES.get(choice, "escalate_to_hitl_full")
