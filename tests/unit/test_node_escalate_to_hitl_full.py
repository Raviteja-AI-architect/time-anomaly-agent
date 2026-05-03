"""Unit tests for src/agent/nodes/escalate_to_hitl_full.py

Spec reference: CLAUDE.md operating model
  "Detect → Agent Action → Wait/Recheck → Escalate to HITL → Close."

Behavior under test:
  - alert_state set to 'HITL_PENDING'.
  - hitl_recommended_action contains "HITL" (full escalation label).
  - hitl_queued_at is an ISO datetime string.
  - Audit event written with event_type='node.escalate_to_hitl_full'.
  - NO import from src.bullhorn — escalation to HITL must not touch BH1 API.
  - Unexpected exception → error dict, never raises.

All DB interaction is mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import subprocess
import uuid
from datetime import date
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agent.state import TimeAnomalyAlertState

# ---------------------------------------------------------------------------
# Module-level patch targets
# ---------------------------------------------------------------------------

_MODULE = "src.agent.nodes.escalate_to_hitl_full"
_WRITE_AUDIT = f"{_MODULE}.write_audit_event"
_GET_SESSION = f"{_MODULE}.get_tenant_session"
_SEND_EMAIL = f"{_MODULE}.send_email"
_BIZ_OUTREACH = f"{_MODULE}.biz_outreach_request_recruiter"

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

TENANT_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
ALERT_ID = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
PLACEMENT_ID = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")


def _base_state(**overrides: Any) -> TimeAnomalyAlertState:
    state: TimeAnomalyAlertState = {
        "alert_id": ALERT_ID,
        "tenant_id": TENANT_ID,
        "placement_id": PLACEMENT_ID,
        "period_end_date": date(2025, 4, 27),
        "alert_type": "A1",
        "severity": "HIGH",
        "alert_state": "DETECTED",
        "retry_count": 3,
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


def _make_session_cm() -> MagicMock:
    """Return a mock async context manager yielding a mock AsyncSession."""
    session = MagicMock()
    session.execute = AsyncMock(return_value=None)
    session.commit = AsyncMock(return_value=None)

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


# ---------------------------------------------------------------------------
# CRITICAL — no src.bullhorn import in the node file
# ---------------------------------------------------------------------------


def test_escalate_to_hitl_full_has_no_bullhorn_import() -> None:
    """The escalate_to_hitl_full node must not import from src.bullhorn.
    Full escalation is a pure HITL handoff — no BH1 API calls."""
    node_path = (
        "/Users/jacksparrow/SANBOX_WORK/time-anomaly-agent"
        "/src/agent/nodes/escalate_to_hitl_full.py"
    )
    result = subprocess.run(
        ["grep", "-n", "from src.bullhorn", node_path],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0, (
        "escalate_to_hitl_full.py imports from src.bullhorn — full escalation must "
        f"be a pure HITL handoff. Offending lines:\n{result.stdout}"
    )


# ---------------------------------------------------------------------------
# Test 1 — alert_state set to HITL_PENDING
# ---------------------------------------------------------------------------


async def test_escalate_to_hitl_full_sets_alert_state_hitl_pending() -> None:
    """The node must set alert_state='HITL_PENDING' so the graph router stops
    automated processing and hands off to the human queue."""
    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await escalate_to_hitl_full(state)

    assert result["alert_state"] == "HITL_PENDING"


# ---------------------------------------------------------------------------
# Test 2 — hitl_recommended_action contains "HITL"
# ---------------------------------------------------------------------------


async def test_escalate_to_hitl_full_recommended_action_contains_hitl() -> None:
    """hitl_recommended_action must contain 'HITL' to clearly identify this as a
    full escalation rather than a targeted BTE action request."""
    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await escalate_to_hitl_full(state)

    action = result["hitl_recommended_action"]
    assert isinstance(action, str), f"hitl_recommended_action is not a str: {action!r}"
    assert "HITL" in action, (
        f"hitl_recommended_action must contain 'HITL', got: {action!r}"
    )


# ---------------------------------------------------------------------------
# Test 3 — audit event written with correct event_type
# ---------------------------------------------------------------------------


async def test_escalate_to_hitl_full_writes_audit_event_with_correct_type() -> None:
    """write_audit_event must be called exactly once with
    event_type='node.escalate_to_hitl_full'."""
    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state()
    session_cm = _make_session_cm()
    audit_mock = AsyncMock()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=audit_mock),
    ):
        await escalate_to_hitl_full(state)

    audit_mock.assert_called_once()
    call_args, call_kwargs = audit_mock.call_args
    all_values = list(call_args) + list(call_kwargs.values())
    assert "node.escalate_to_hitl_full" in all_values, (
        f"write_audit_event not called with event_type='node.escalate_to_hitl_full'. "
        f"Call: {audit_mock.call_args}"
    )


# ---------------------------------------------------------------------------
# Test 4 — hitl_queued_at is an ISO datetime string
# ---------------------------------------------------------------------------


async def test_escalate_to_hitl_full_queued_at_is_iso_string() -> None:
    """hitl_queued_at must be an ISO datetime string for dashboard sort/display."""
    from datetime import datetime

    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await escalate_to_hitl_full(state)

    queued_at = result["hitl_queued_at"]
    assert isinstance(queued_at, str), f"hitl_queued_at is not a str: {queued_at!r}"
    parsed = datetime.fromisoformat(queued_at)
    assert parsed is not None


# ---------------------------------------------------------------------------
# Test 5 — current_node is set
# ---------------------------------------------------------------------------


async def test_escalate_to_hitl_full_sets_current_node() -> None:
    """The node must stamp current_node='escalate_to_hitl_full' for debug tracing."""
    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await escalate_to_hitl_full(state)

    assert result["current_node"] == "escalate_to_hitl_full"


# ---------------------------------------------------------------------------
# Test 6 — exception returns error dict, never raises
# ---------------------------------------------------------------------------


async def test_escalate_to_hitl_full_exception_returns_error_dict_never_raises() -> None:
    """An unexpected exception inside the node must be caught and returned as an
    error dict. The node must NEVER propagate exceptions."""
    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state()
    broken_cm = MagicMock()
    broken_cm.__aenter__ = AsyncMock(side_effect=RuntimeError("connection pool exhausted"))
    broken_cm.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(_GET_SESSION, return_value=broken_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await escalate_to_hitl_full(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "escalate_to_hitl_full"


# ---------------------------------------------------------------------------
# Tests 7-9 — Phase 7 email path (biz_outreach_request_recruiter)
# ---------------------------------------------------------------------------


def _make_session_cm_with_placement() -> MagicMock:
    """Session CM whose execute() returns a fetchone-able MagicMock (for placement query)."""
    row = MagicMock()
    row.candidate_name = "Alice Smith"
    row.client_name = "Acme Corp"
    execute_result = MagicMock()
    execute_result.fetchone.return_value = row

    session = MagicMock()
    session.execute = AsyncMock(return_value=execute_result)
    session.commit = AsyncMock(return_value=None)

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


def _fake_rendered_email() -> MagicMock:
    rendered = MagicMock()
    rendered.subject = "Action Required"
    rendered.body_html = "<p>Please review.</p>"
    rendered.body_text = "Please review."
    return rendered


async def test_escalate_to_hitl_full_sends_email_when_recruiter_address_present() -> None:
    """When recruiter_email_address is in state, send_email must be called once."""
    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state(recruiter_email_address="recruiter@example.com")
    session_cm = _make_session_cm_with_placement()

    send_mock = AsyncMock(return_value="re-msg-123")
    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
        patch(_BIZ_OUTREACH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL, new=send_mock),
    ):
        result = await escalate_to_hitl_full(state)

    send_mock.assert_called_once()
    assert result["alert_state"] == "HITL_PENDING"


async def test_escalate_to_hitl_full_email_failure_is_nonfatal() -> None:
    """Even if send_email raises, HITL escalation must complete with alert_state='HITL_PENDING'."""
    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state(recruiter_email_address="recruiter@example.com")
    session_cm = _make_session_cm_with_placement()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
        patch(_BIZ_OUTREACH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL, new=AsyncMock(side_effect=Exception("resend down"))),
    ):
        result = await escalate_to_hitl_full(state)

    assert result.get("alert_state") == "HITL_PENDING"
    assert result.get("error_message") is None


async def test_escalate_to_hitl_full_no_placement_falls_back_to_employee() -> None:
    """Without a placement_id, biz_outreach_request_recruiter is still called with candidate_name='Employee'."""
    from src.agent.nodes.escalate_to_hitl_full import escalate_to_hitl_full

    state = _base_state(recruiter_email_address="recruiter@example.com", placement_id=None)
    session_cm = _make_session_cm_with_placement()

    render_mock = AsyncMock(return_value=_fake_rendered_email())
    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
        patch(_BIZ_OUTREACH, new=render_mock),
        patch(_SEND_EMAIL, new=AsyncMock(return_value="re-msg-xyz")),
    ):
        result = await escalate_to_hitl_full(state)

    render_mock.assert_called_once()
    _, kwargs = render_mock.call_args
    assert kwargs.get("candidate_name") == "Employee"
    assert result.get("alert_state") == "HITL_PENDING"
