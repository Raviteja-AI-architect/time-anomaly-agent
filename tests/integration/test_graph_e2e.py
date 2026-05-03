"""End-to-end graph routing tests for TimeAnomaly StateGraph.

All individual node functions are replaced with async fakes so no live DB or
external services are required.  These tests exercise graph *wiring* — that
conditional edges route to the correct next node given specific state values.

Flows covered
-------------
1. No new alerts detected → run_detectors completes → END (send_sms never called)
2. New alert → SMS outreach → reply choice 1 ("will submit") → recruiter email → close
3. New alert → SMS outreach → reply choice 2 ("already submitted") → close
4. New alert → SMS outreach → reply choice 3 ("not active") → request_human_dnw → END
5. New alert → SMS outreach → reply choice 4 (unrecognised) → escalate_to_hitl_full → END
6. run_detectors error → escalate_to_hitl_full → END
7. BH write sub-chain: confirm_intent → add_placement_note → verify_write → close_alert
8. BH write sub-chain: confirm_intent failure → escalate_to_hitl_full
"""

from __future__ import annotations

import uuid
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from src.agent.state import TimeAnomalyAlertState

pytestmark = pytest.mark.asyncio

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

_TENANT_ID = uuid.uuid4()
_ALERT_ID = uuid.uuid4()
_PLACEMENT_ID = uuid.uuid4()

_BASE_INPUT: dict = {
    "alert_id": _ALERT_ID,
    "tenant_id": _TENANT_ID,
    "placement_id": _PLACEMENT_ID,
    "period_end_date": date(2025, 3, 7),
}


def _ok(name: str, extra: dict | None = None) -> AsyncMock:
    """Return an AsyncMock that simulates a healthy node response."""
    payload: dict = {"current_node": name, "error_message": None}
    if extra:
        payload.update(extra)
    return AsyncMock(return_value=payload)


def _err(name: str, message: str = "simulated error") -> AsyncMock:
    return AsyncMock(return_value={"current_node": name, "error_message": message})


_load_alert_ok = _ok(
    "load_alert",
    {
        "placement_id": _PLACEMENT_ID,
        "period_end_date": date(2025, 3, 7),
        "alert_type": "A1",
        "severity": "MEDIUM",
        "alert_state": "NEW",
    },
)

_run_detectors_with_alerts = _ok(
    "run_detectors",
    {"detected_alert_ids": [str(uuid.uuid4())]},
)

_run_detectors_no_alerts = _ok("run_detectors", {"detected_alert_ids": []})

_send_sms_ok = _ok(
    "send_sms",
    {
        "sms_conversation_id": str(uuid.uuid4()),
        "sms_outreach_sent_at": "2025-03-07T10:00:00+00:00",
    },
)

_wait_for_reply_ok = _ok(
    "wait_for_reply",
    {"alert_state": "WAITING_REPLY", "sla_fire_at": "2025-03-08T10:00:00+00:00"},
)

_close_alert_ok = _ok("close_alert", {"alert_state": "RESOLVED"})

_send_recruiter_email_ok = _ok("send_recruiter_email")

_set_resolution_state_ok = _ok("set_resolution_state", {"alert_state": "EMPLOYEE_CORRECTED"})

_request_human_dnw_ok = _ok(
    "request_human_dnw",
    {
        "alert_state": "HITL_PENDING",
        "hitl_request_id": uuid.uuid4(),
        "hitl_recommended_action": "Mark timesheet DNW in BTE",
    },
)

_escalate_ok = _ok(
    "escalate_to_hitl_full",
    {
        "alert_state": "HITL_PENDING",
        "hitl_request_id": uuid.uuid4(),
        "hitl_recommended_action": "Full HITL escalation",
    },
)

_confirm_intent_ok = _ok("confirm_intent", {"confirm_intent_confirmed": True})
_confirm_intent_fail = AsyncMock(
    return_value={
        "confirm_intent_confirmed": False,
        "error_message": "intent gate failed",
        "current_node": "confirm_intent",
    }
)

_add_placement_note_ok = _ok(
    "add_placement_note",
    {"bullhorn_write_result": {"changedEntityId": str(_PLACEMENT_ID), "outcome": "note_added_stub"}},
)

_verify_write_ok = _ok("verify_write")


def _parse_reply_fake(choice: str) -> AsyncMock:
    return _ok("parse_reply", {"employee_reply_choice": choice, "inbound_sms_body": choice})


def _thread() -> dict:
    return {"configurable": {"thread_id": str(uuid.uuid4())}}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_no_new_alerts_ends_without_sms():
    """When run_detectors finds no candidates the graph reaches END via _route_after_detectors."""
    from src.agent.graph import build_graph

    mock_sms = AsyncMock(return_value={"current_node": "send_sms", "error_message": None})

    with (
        patch("src.agent.graph.load_alert", _load_alert_ok),
        patch("src.agent.graph.run_detectors", _run_detectors_no_alerts),
        patch("src.agent.graph.send_sms", mock_sms),
        patch("src.agent.graph.wait_for_reply", _ok("wait_for_reply")),
        patch("src.agent.graph.parse_reply", _ok("parse_reply")),
        patch("src.agent.graph.send_recruiter_email", _ok("send_recruiter_email")),
        patch("src.agent.graph.close_alert", _close_alert_ok),
        patch("src.agent.graph.request_human_dnw", _ok("request_human_dnw")),
        patch("src.agent.graph.request_human_reverse_dnw", _ok("request_human_reverse_dnw")),
        patch("src.agent.graph.escalate_to_hitl_full", _escalate_ok),
        patch("src.agent.graph.confirm_intent", _ok("confirm_intent")),
        patch("src.agent.graph.verify_write", _ok("verify_write")),
        patch("src.agent.graph.apply_charge_hold", _ok("apply_charge_hold")),
        patch("src.agent.graph.release_charge_hold", _ok("release_charge_hold")),
        patch("src.agent.graph.update_placement_end_date", _ok("update_placement_end_date")),
        patch("src.agent.graph.update_placement_status", _ok("update_placement_status")),
        patch("src.agent.graph.add_placement_note", _ok("add_placement_note")),
    ):
        graph = build_graph()
        result = await graph.ainvoke(_BASE_INPUT, config=_thread())

    assert result.get("current_node") == "run_detectors"
    assert result.get("error_message") is None
    assert mock_sms.call_count == 0, "send_sms must NOT run when no alerts detected"


async def test_choice_1_will_submit_routes_to_recruiter_then_close():
    """Reply choice 1 → send_recruiter_email → set_resolution_state → close_alert."""
    from src.agent.graph import build_graph

    mock_close = AsyncMock(return_value={"alert_state": "EMPLOYEE_CORRECTED", "current_node": "close_alert", "error_message": None})
    mock_escalate = AsyncMock(return_value={"alert_state": "HITL_PENDING", "current_node": "escalate_to_hitl_full", "error_message": None})

    with (
        patch("src.agent.graph.load_alert", _load_alert_ok),
        patch("src.agent.graph.run_detectors", _run_detectors_with_alerts),
        patch("src.agent.graph.send_sms", _send_sms_ok),
        patch("src.agent.graph.wait_for_reply", _wait_for_reply_ok),
        patch("src.agent.graph.parse_reply", _parse_reply_fake("1")),
        patch("src.agent.graph.send_recruiter_email", _send_recruiter_email_ok),
        patch("src.agent.graph.set_resolution_state", _set_resolution_state_ok),
        patch("src.agent.graph.close_alert", mock_close),
        patch("src.agent.graph.request_human_dnw", _ok("request_human_dnw")),
        patch("src.agent.graph.request_human_reverse_dnw", _ok("request_human_reverse_dnw")),
        patch("src.agent.graph.escalate_to_hitl_full", mock_escalate),
        patch("src.agent.graph.confirm_intent", _ok("confirm_intent")),
        patch("src.agent.graph.verify_write", _ok("verify_write")),
        patch("src.agent.graph.apply_charge_hold", _ok("apply_charge_hold")),
        patch("src.agent.graph.release_charge_hold", _ok("release_charge_hold")),
        patch("src.agent.graph.update_placement_end_date", _ok("update_placement_end_date")),
        patch("src.agent.graph.update_placement_status", _ok("update_placement_status")),
        patch("src.agent.graph.add_placement_note", _ok("add_placement_note")),
    ):
        graph = build_graph()
        result = await graph.ainvoke(_BASE_INPUT, config=_thread())

    assert result.get("current_node") == "close_alert"
    assert result.get("alert_state") == "EMPLOYEE_CORRECTED"
    assert mock_close.call_count == 1
    assert mock_escalate.call_count == 0


async def test_choice_2_already_submitted_routes_to_close():
    """Reply choice 2 → set_resolution_state → close_alert (no recruiter email)."""
    from src.agent.graph import build_graph

    mock_close = AsyncMock(return_value={"alert_state": "EMPLOYEE_CORRECTED", "current_node": "close_alert", "error_message": None})
    mock_recruiter = AsyncMock(return_value={"current_node": "send_recruiter_email", "error_message": None})

    with (
        patch("src.agent.graph.load_alert", _load_alert_ok),
        patch("src.agent.graph.run_detectors", _run_detectors_with_alerts),
        patch("src.agent.graph.send_sms", _send_sms_ok),
        patch("src.agent.graph.wait_for_reply", _wait_for_reply_ok),
        patch("src.agent.graph.parse_reply", _parse_reply_fake("2")),
        patch("src.agent.graph.send_recruiter_email", mock_recruiter),
        patch("src.agent.graph.set_resolution_state", _set_resolution_state_ok),
        patch("src.agent.graph.close_alert", mock_close),
        patch("src.agent.graph.request_human_dnw", _ok("request_human_dnw")),
        patch("src.agent.graph.request_human_reverse_dnw", _ok("request_human_reverse_dnw")),
        patch("src.agent.graph.escalate_to_hitl_full", _ok("escalate_to_hitl_full")),
        patch("src.agent.graph.confirm_intent", _ok("confirm_intent")),
        patch("src.agent.graph.verify_write", _ok("verify_write")),
        patch("src.agent.graph.apply_charge_hold", _ok("apply_charge_hold")),
        patch("src.agent.graph.release_charge_hold", _ok("release_charge_hold")),
        patch("src.agent.graph.update_placement_end_date", _ok("update_placement_end_date")),
        patch("src.agent.graph.update_placement_status", _ok("update_placement_status")),
        patch("src.agent.graph.add_placement_note", _ok("add_placement_note")),
    ):
        graph = build_graph()
        result = await graph.ainvoke(_BASE_INPUT, config=_thread())

    assert result.get("current_node") == "close_alert"
    assert result.get("alert_state") == "EMPLOYEE_CORRECTED"
    assert mock_recruiter.call_count == 0, "send_recruiter_email must NOT run for choice 2"


async def test_choice_3_not_active_routes_to_hitl_dnw():
    """Reply choice 3 → request_human_dnw → END."""
    from src.agent.graph import build_graph

    mock_dnw = AsyncMock(
        return_value={
            "alert_state": "HITL_PENDING",
            "hitl_request_id": uuid.uuid4(),
            "hitl_recommended_action": "Mark timesheet DNW in BTE",
            "current_node": "request_human_dnw",
            "error_message": None,
        }
    )
    mock_close = AsyncMock(return_value={"current_node": "close_alert", "error_message": None})

    with (
        patch("src.agent.graph.load_alert", _load_alert_ok),
        patch("src.agent.graph.run_detectors", _run_detectors_with_alerts),
        patch("src.agent.graph.send_sms", _send_sms_ok),
        patch("src.agent.graph.wait_for_reply", _wait_for_reply_ok),
        patch("src.agent.graph.parse_reply", _parse_reply_fake("3")),
        patch("src.agent.graph.send_recruiter_email", _ok("send_recruiter_email")),
        patch("src.agent.graph.close_alert", mock_close),
        patch("src.agent.graph.request_human_dnw", mock_dnw),
        patch("src.agent.graph.request_human_reverse_dnw", _ok("request_human_reverse_dnw")),
        patch("src.agent.graph.escalate_to_hitl_full", _ok("escalate_to_hitl_full")),
        patch("src.agent.graph.confirm_intent", _ok("confirm_intent")),
        patch("src.agent.graph.verify_write", _ok("verify_write")),
        patch("src.agent.graph.apply_charge_hold", _ok("apply_charge_hold")),
        patch("src.agent.graph.release_charge_hold", _ok("release_charge_hold")),
        patch("src.agent.graph.update_placement_end_date", _ok("update_placement_end_date")),
        patch("src.agent.graph.update_placement_status", _ok("update_placement_status")),
        patch("src.agent.graph.add_placement_note", _ok("add_placement_note")),
    ):
        graph = build_graph()
        result = await graph.ainvoke(_BASE_INPUT, config=_thread())

    assert result.get("current_node") == "request_human_dnw"
    assert result.get("alert_state") == "HITL_PENDING"
    assert mock_dnw.call_count == 1
    assert mock_close.call_count == 0


async def test_choice_4_unrecognised_routes_to_full_hitl():
    """Reply choice 4 → escalate_to_hitl_full → END."""
    from src.agent.graph import build_graph

    mock_escalate = AsyncMock(
        return_value={
            "alert_state": "HITL_PENDING",
            "hitl_request_id": uuid.uuid4(),
            "current_node": "escalate_to_hitl_full",
            "error_message": None,
        }
    )

    with (
        patch("src.agent.graph.load_alert", _load_alert_ok),
        patch("src.agent.graph.run_detectors", _run_detectors_with_alerts),
        patch("src.agent.graph.send_sms", _send_sms_ok),
        patch("src.agent.graph.wait_for_reply", _wait_for_reply_ok),
        patch("src.agent.graph.parse_reply", _parse_reply_fake("4")),
        patch("src.agent.graph.send_recruiter_email", _ok("send_recruiter_email")),
        patch("src.agent.graph.close_alert", _ok("close_alert")),
        patch("src.agent.graph.request_human_dnw", _ok("request_human_dnw")),
        patch("src.agent.graph.request_human_reverse_dnw", _ok("request_human_reverse_dnw")),
        patch("src.agent.graph.escalate_to_hitl_full", mock_escalate),
        patch("src.agent.graph.confirm_intent", _ok("confirm_intent")),
        patch("src.agent.graph.verify_write", _ok("verify_write")),
        patch("src.agent.graph.apply_charge_hold", _ok("apply_charge_hold")),
        patch("src.agent.graph.release_charge_hold", _ok("release_charge_hold")),
        patch("src.agent.graph.update_placement_end_date", _ok("update_placement_end_date")),
        patch("src.agent.graph.update_placement_status", _ok("update_placement_status")),
        patch("src.agent.graph.add_placement_note", _ok("add_placement_note")),
    ):
        graph = build_graph()
        result = await graph.ainvoke(_BASE_INPUT, config=_thread())

    assert result.get("current_node") == "escalate_to_hitl_full"
    assert result.get("alert_state") == "HITL_PENDING"
    assert mock_escalate.call_count == 1


async def test_run_detectors_error_escalates_to_hitl():
    """An error from run_detectors skips SMS and goes straight to escalation."""
    from src.agent.graph import build_graph

    mock_sms = AsyncMock(return_value={"current_node": "send_sms", "error_message": None})
    mock_escalate = AsyncMock(
        return_value={
            "alert_state": "HITL_PENDING",
            "current_node": "escalate_to_hitl_full",
            "error_message": None,
        }
    )

    with (
        patch("src.agent.graph.load_alert", _load_alert_ok),
        patch("src.agent.graph.run_detectors", _err("run_detectors", "DB timeout")),
        patch("src.agent.graph.send_sms", mock_sms),
        patch("src.agent.graph.wait_for_reply", _ok("wait_for_reply")),
        patch("src.agent.graph.parse_reply", _ok("parse_reply")),
        patch("src.agent.graph.send_recruiter_email", _ok("send_recruiter_email")),
        patch("src.agent.graph.close_alert", _ok("close_alert")),
        patch("src.agent.graph.request_human_dnw", _ok("request_human_dnw")),
        patch("src.agent.graph.request_human_reverse_dnw", _ok("request_human_reverse_dnw")),
        patch("src.agent.graph.escalate_to_hitl_full", mock_escalate),
        patch("src.agent.graph.confirm_intent", _ok("confirm_intent")),
        patch("src.agent.graph.verify_write", _ok("verify_write")),
        patch("src.agent.graph.apply_charge_hold", _ok("apply_charge_hold")),
        patch("src.agent.graph.release_charge_hold", _ok("release_charge_hold")),
        patch("src.agent.graph.update_placement_end_date", _ok("update_placement_end_date")),
        patch("src.agent.graph.update_placement_status", _ok("update_placement_status")),
        patch("src.agent.graph.add_placement_note", _ok("add_placement_note")),
    ):
        graph = build_graph()
        result = await graph.ainvoke(_BASE_INPUT, config=_thread())

    assert result.get("current_node") == "escalate_to_hitl_full"
    assert mock_sms.call_count == 0, "send_sms must NOT run when detectors error"
    assert mock_escalate.call_count == 1


async def test_bh_write_chain_add_placement_note():
    """BH sub-chain: confirm_intent → add_placement_note → verify_write → close_alert."""
    from src.agent.graph import build_graph

    mock_close = AsyncMock(return_value={"alert_state": "RESOLVED", "current_node": "close_alert", "error_message": None})
    mock_add_note = AsyncMock(
        return_value={
            "bullhorn_write_result": {
                "changedEntityId": str(_PLACEMENT_ID),
                "outcome": "note_added_stub",
            },
            "current_node": "add_placement_note",
            "error_message": None,
        }
    )

    # Entry state pre-sets confirm_intent not yet confirmed, pending action = add_placement_note.
    # In the main graph confirm_intent is not on the main detection flow; we invoke it
    # via a separate thread starting from confirm_intent by setting entry_point manually.
    # Since LangGraph requires a fixed entry point, we exercise the sub-chain via the
    # compiled graph's node call mechanism directly, verifying the routing functions.
    from langgraph.graph import END, StateGraph
    from langgraph.checkpoint.memory import MemorySaver

    from src.agent.graph import _route_bh_action, _route_after_verify

    g = StateGraph(TimeAnomalyAlertState)
    mock_set_resolution = AsyncMock(
        return_value={"alert_state": "AGENT_AUTO_RESOLVED", "current_node": "set_resolution_state", "error_message": None}
    )

    g.add_node("confirm_intent", _confirm_intent_ok)
    g.add_node("add_placement_note", mock_add_note)
    g.add_node("verify_write", _verify_write_ok)
    g.add_node("set_resolution_state", mock_set_resolution)
    g.add_node("close_alert", mock_close)
    g.add_node("escalate_to_hitl_full", _escalate_ok)

    g.set_entry_point("confirm_intent")
    g.add_conditional_edges(
        "confirm_intent",
        _route_bh_action,
        {
            "add_placement_note": "add_placement_note",
            "apply_charge_hold": "escalate_to_hitl_full",
            "release_charge_hold": "escalate_to_hitl_full",
            "update_placement_end_date": "escalate_to_hitl_full",
            "update_placement_status": "escalate_to_hitl_full",
            "escalate_to_hitl_full": "escalate_to_hitl_full",
        },
    )
    g.add_edge("add_placement_note", "verify_write")
    g.add_conditional_edges(
        "verify_write",
        _route_after_verify,
        {"set_resolution_state": "set_resolution_state", "escalate_to_hitl_full": "escalate_to_hitl_full"},
    )
    g.add_edge("set_resolution_state", "close_alert")
    g.add_edge("close_alert", END)
    g.add_edge("escalate_to_hitl_full", END)

    sub_graph = g.compile(checkpointer=MemorySaver())

    bh_input = {
        **_BASE_INPUT,
        "pending_bh_action": "add_placement_note",
    }
    result = await sub_graph.ainvoke(bh_input, config=_thread())

    assert result.get("current_node") == "close_alert"
    assert result.get("alert_state") == "RESOLVED"
    assert mock_add_note.call_count == 1
    assert mock_close.call_count == 1


async def test_bh_write_chain_confirm_intent_failure_escalates():
    """confirm_intent sets confirmed=False → _route_bh_action → escalate_to_hitl_full."""
    from langgraph.graph import END, StateGraph
    from langgraph.checkpoint.memory import MemorySaver

    from src.agent.graph import _route_bh_action, _route_after_verify

    mock_escalate = AsyncMock(
        return_value={
            "alert_state": "HITL_PENDING",
            "current_node": "escalate_to_hitl_full",
            "error_message": None,
        }
    )
    mock_add_note = AsyncMock(return_value={"current_node": "add_placement_note", "error_message": None})

    g = StateGraph(TimeAnomalyAlertState)
    g.add_node("confirm_intent", _confirm_intent_fail)
    g.add_node("add_placement_note", mock_add_note)
    g.add_node("verify_write", _verify_write_ok)
    g.add_node("close_alert", _close_alert_ok)
    g.add_node("escalate_to_hitl_full", mock_escalate)

    g.set_entry_point("confirm_intent")
    g.add_conditional_edges(
        "confirm_intent",
        _route_bh_action,
        {
            "add_placement_note": "add_placement_note",
            "apply_charge_hold": "escalate_to_hitl_full",
            "release_charge_hold": "escalate_to_hitl_full",
            "update_placement_end_date": "escalate_to_hitl_full",
            "update_placement_status": "escalate_to_hitl_full",
            "escalate_to_hitl_full": "escalate_to_hitl_full",
        },
    )
    g.add_edge("add_placement_note", "verify_write")
    g.add_conditional_edges(
        "verify_write",
        _route_after_verify,
        {"close_alert": "close_alert", "escalate_to_hitl_full": "escalate_to_hitl_full"},
    )
    g.add_edge("close_alert", END)
    g.add_edge("escalate_to_hitl_full", END)

    sub_graph = g.compile(checkpointer=MemorySaver())

    bh_input = {**_BASE_INPUT, "pending_bh_action": "add_placement_note"}
    result = await sub_graph.ainvoke(bh_input, config=_thread())

    assert result.get("current_node") == "escalate_to_hitl_full"
    assert mock_add_note.call_count == 0, "add_placement_note must NOT run when confirm fails"
    assert mock_escalate.call_count == 1
