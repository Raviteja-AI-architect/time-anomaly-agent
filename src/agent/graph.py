"""time_anomaly_graph — LangGraph StateGraph for the Time Anomaly Alert agent.

Main detection/outreach flow
-----------------------------
  load_alert → run_detectors → [_route_after_detectors]
    ├─ has new alerts → send_sms → wait_for_reply → parse_reply → [route_branch]
    │    ├─ choice 1 → send_recruiter_email → set_resolution_state → close_alert → END
    │    ├─ choice 2 → set_resolution_state → close_alert → END
    │    ├─ choice 3 → request_human_dnw → END
    │    └─ choice 4 / error → escalate_to_hitl_full → END
    ├─ no new alerts → END
    └─ error → escalate_to_hitl_full → END

BH write sub-chain (entry: set state['pending_bh_action'], route to confirm_intent)
-----------------------------
  confirm_intent → [_route_bh_action]
    ├─ 'apply_charge_hold'         → apply_charge_hold → verify_write
    ├─ 'release_charge_hold'       → release_charge_hold → verify_write
    ├─ 'update_placement_end_date' → update_placement_end_date → verify_write
    ├─ 'update_placement_status'   → update_placement_status → verify_write
    ├─ 'add_placement_note'        → add_placement_note → verify_write
    └─ error / unrecognised        → escalate_to_hitl_full → END
  verify_write → [_route_after_verify]
    ├─ error → escalate_to_hitl_full → END
    └─ success → set_resolution_state → close_alert → END

Standalone node (not on main flow):
  request_human_reverse_dnw → END

Checkpointer
-----------
  Production: AsyncPostgresSaver (langgraph.checkpoint.postgres.aio) for durable
              cross-process state.
  Tests/local: MemorySaver (default when checkpointer=None).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from src.agent.nodes import (
    add_placement_note,
    apply_charge_hold,
    close_alert,
    confirm_intent,
    escalate_to_hitl_full,
    load_alert,
    parse_reply,
    release_charge_hold,
    request_human_dnw,
    request_human_reverse_dnw,
    route_branch,
    run_detectors,
    send_recruiter_email,
    send_sms,
    set_resolution_state,
    update_placement_end_date,
    update_placement_status,
    verify_write,
    wait_for_reply,
)
from src.agent.state import TimeAnomalyAlertState

if TYPE_CHECKING:
    from langgraph.graph.state import CompiledStateGraph

_BH_WRITE_NODES = frozenset(
    {
        "apply_charge_hold",
        "release_charge_hold",
        "update_placement_end_date",
        "update_placement_status",
        "add_placement_note",
    }
)


# ---------------------------------------------------------------------------
# Router helpers
# ---------------------------------------------------------------------------


def _route_after_detectors(state: TimeAnomalyAlertState) -> str:
    """Route to send_sms when new alerts were persisted; END otherwise."""
    if state.get("error_message"):
        return "escalate_to_hitl_full"
    if state.get("detected_alert_ids"):
        return "send_sms"
    return END


def _route_bh_action(state: TimeAnomalyAlertState) -> str:
    """Fan-out from confirm_intent to the correct BH write node."""
    if not state.get("confirm_intent_confirmed"):
        return "escalate_to_hitl_full"
    action = state.get("pending_bh_action") or ""
    if action in _BH_WRITE_NODES:
        return action
    return "escalate_to_hitl_full"


def _route_after_verify(state: TimeAnomalyAlertState) -> str:
    """Route to set_resolution_state on success, escalate to HITL on error."""
    if state.get("error_message"):
        return "escalate_to_hitl_full"
    return "set_resolution_state"


# ---------------------------------------------------------------------------
# Graph factory
# ---------------------------------------------------------------------------


def build_graph(
    checkpointer: BaseCheckpointSaver | None = None,
    interrupt_before: list[str] | None = None,
) -> "CompiledStateGraph":
    """Compile and return the TimeAnomaly StateGraph.

    Args:
        checkpointer: LangGraph checkpoint saver.  Defaults to MemorySaver when
                      None (suitable for tests and local dev).  Pass
                      AsyncPostgresSaver for production durability.
        interrupt_before: Optional list of node names at which the graph should
                          pause before execution (e.g. ``["parse_reply"]`` for
                          the production wait-for-reply pattern).  When None the
                          graph runs continuously, which is the correct behaviour
                          for unit/e2e tests.

    Returns:
        Compiled LangGraph StateGraph.
    """
    if checkpointer is None:
        checkpointer = MemorySaver()

    g = StateGraph(TimeAnomalyAlertState)

    # ----------------------------------------------------------------- nodes
    g.add_node("load_alert", load_alert)
    g.add_node("run_detectors", run_detectors)
    g.add_node("send_sms", send_sms)
    g.add_node("wait_for_reply", wait_for_reply)
    g.add_node("parse_reply", parse_reply)
    g.add_node("send_recruiter_email", send_recruiter_email)
    g.add_node("close_alert", close_alert)
    g.add_node("request_human_dnw", request_human_dnw)
    g.add_node("request_human_reverse_dnw", request_human_reverse_dnw)
    g.add_node("escalate_to_hitl_full", escalate_to_hitl_full)

    # BH write sub-chain
    g.add_node("confirm_intent", confirm_intent)
    g.add_node("verify_write", verify_write)
    g.add_node("set_resolution_state", set_resolution_state)
    g.add_node("apply_charge_hold", apply_charge_hold)
    g.add_node("release_charge_hold", release_charge_hold)
    g.add_node("update_placement_end_date", update_placement_end_date)
    g.add_node("update_placement_status", update_placement_status)
    g.add_node("add_placement_note", add_placement_note)

    # ------------------------------------------------------- main flow edges
    g.set_entry_point("load_alert")
    g.add_edge("load_alert", "run_detectors")

    g.add_conditional_edges(
        "run_detectors",
        _route_after_detectors,
        {
            "send_sms": "send_sms",
            "escalate_to_hitl_full": "escalate_to_hitl_full",
            END: END,
        },
    )

    g.add_edge("send_sms", "wait_for_reply")
    g.add_edge("wait_for_reply", "parse_reply")

    g.add_conditional_edges(
        "parse_reply",
        route_branch,
        {
            "send_recruiter_email": "send_recruiter_email",
            "set_resolution_state": "set_resolution_state",
            "request_human_dnw": "request_human_dnw",
            "escalate_to_hitl_full": "escalate_to_hitl_full",
        },
    )

    # Choice 1: recruiter notified → resolve → close
    g.add_edge("send_recruiter_email", "set_resolution_state")

    # Terminal edges (main flow)
    g.add_edge("close_alert", END)
    g.add_edge("request_human_dnw", END)
    g.add_edge("request_human_reverse_dnw", END)
    g.add_edge("escalate_to_hitl_full", END)

    # ----------------------------------------------- BH write sub-chain edges
    g.add_conditional_edges(
        "confirm_intent",
        _route_bh_action,
        {
            "apply_charge_hold": "apply_charge_hold",
            "release_charge_hold": "release_charge_hold",
            "update_placement_end_date": "update_placement_end_date",
            "update_placement_status": "update_placement_status",
            "add_placement_note": "add_placement_note",
            "escalate_to_hitl_full": "escalate_to_hitl_full",
        },
    )

    for bh_node in _BH_WRITE_NODES:
        g.add_edge(bh_node, "verify_write")

    g.add_conditional_edges(
        "verify_write",
        _route_after_verify,
        {
            "set_resolution_state": "set_resolution_state",
            "escalate_to_hitl_full": "escalate_to_hitl_full",
        },
    )

    g.add_edge("set_resolution_state", "close_alert")

    compile_kwargs: dict = {"checkpointer": checkpointer}
    if interrupt_before:
        compile_kwargs["interrupt_before"] = interrupt_before
    return g.compile(**compile_kwargs)
