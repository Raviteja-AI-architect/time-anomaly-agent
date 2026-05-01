"""Unit tests for src/agent/nodes/request_human_reverse_dnw.py

Spec reference: CLAUDE.md hard rule #8
  "BTE actions are always HITL. No exceptions, ever. The agent never logs into BTE."

Action authority split:
  "HITL only (no automation): reverse DNW in BTE"

Behavior under test:
  - alert_state is set to 'HITL_PENDING'.
  - hitl_recommended_action contains "Reverse" and "DNW".
  - Audit event written with event_type='node.request_human_reverse_dnw'.
  - NO import from src.bullhorn — BTE is HITL-only.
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

_MODULE = "src.agent.nodes.request_human_reverse_dnw"
_WRITE_AUDIT = f"{_MODULE}.write_audit_event"
_GET_SESSION = f"{_MODULE}.get_tenant_session"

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
        "severity": "MEDIUM",
        "alert_state": "HITL_PENDING",
        "retry_count": 0,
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


def test_request_human_reverse_dnw_has_no_bullhorn_import() -> None:
    """The request_human_reverse_dnw node must NEVER import from src.bullhorn.
    BTE reverse-DNW is always a human action (CLAUDE.md rule #8)."""
    node_path = (
        "/Users/jacksparrow/SANBOX_WORK/time-anomaly-agent"
        "/src/agent/nodes/request_human_reverse_dnw.py"
    )
    result = subprocess.run(
        ["grep", "-n", "from src.bullhorn", node_path],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0, (
        "request_human_reverse_dnw.py imports from src.bullhorn — this violates the "
        f"HITL-only boundary for BTE actions. Offending lines:\n{result.stdout}"
    )


# ---------------------------------------------------------------------------
# Test 1 — alert_state set to HITL_PENDING
# ---------------------------------------------------------------------------


async def test_request_human_reverse_dnw_sets_alert_state_hitl_pending() -> None:
    """The node must set alert_state='HITL_PENDING'."""
    from src.agent.nodes.request_human_reverse_dnw import request_human_reverse_dnw

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_reverse_dnw(state)

    assert result["alert_state"] == "HITL_PENDING"


# ---------------------------------------------------------------------------
# Test 2 — hitl_recommended_action references reverse and DNW
# ---------------------------------------------------------------------------


async def test_request_human_reverse_dnw_recommended_action_contains_reverse_and_dnw() -> None:
    """hitl_recommended_action must reference both 'Reverse' (or 'reverse') and 'DNW'
    to clearly distinguish this from the forward DNW request."""
    from src.agent.nodes.request_human_reverse_dnw import request_human_reverse_dnw

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_reverse_dnw(state)

    action = result["hitl_recommended_action"]
    assert isinstance(action, str), f"hitl_recommended_action is not a str: {action!r}"
    assert "DNW" in action, (
        f"hitl_recommended_action must contain 'DNW', got: {action!r}"
    )
    assert "everse" in action, (
        f"hitl_recommended_action must contain 'Reverse'/'reverse', got: {action!r}"
    )


# ---------------------------------------------------------------------------
# Test 3 — audit event written with correct event_type
# ---------------------------------------------------------------------------


async def test_request_human_reverse_dnw_writes_audit_event_with_correct_type() -> None:
    """write_audit_event must be called once with
    event_type='node.request_human_reverse_dnw'."""
    from src.agent.nodes.request_human_reverse_dnw import request_human_reverse_dnw

    state = _base_state()
    session_cm = _make_session_cm()
    audit_mock = AsyncMock()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=audit_mock),
    ):
        await request_human_reverse_dnw(state)

    audit_mock.assert_called_once()
    call_args, call_kwargs = audit_mock.call_args
    all_values = list(call_args) + list(call_kwargs.values())
    assert "node.request_human_reverse_dnw" in all_values, (
        f"write_audit_event not called with event_type='node.request_human_reverse_dnw'. "
        f"Call: {audit_mock.call_args}"
    )


# ---------------------------------------------------------------------------
# Test 4 — hitl_request_id is a valid UUID
# ---------------------------------------------------------------------------


async def test_request_human_reverse_dnw_hitl_request_id_is_uuid() -> None:
    """hitl_request_id must be a UUID to uniquely identify the HITL queue entry."""
    from src.agent.nodes.request_human_reverse_dnw import request_human_reverse_dnw

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_reverse_dnw(state)

    rid = result["hitl_request_id"]
    if isinstance(rid, str):
        rid = uuid.UUID(rid)
    assert isinstance(rid, uuid.UUID), f"hitl_request_id is not a UUID: {rid!r}"


# ---------------------------------------------------------------------------
# Test 5 — exception returns error dict, never raises
# ---------------------------------------------------------------------------


async def test_request_human_reverse_dnw_exception_returns_error_dict_never_raises() -> None:
    """An unexpected exception inside the node must be caught and returned as an
    error dict. The node must NEVER propagate exceptions."""
    from src.agent.nodes.request_human_reverse_dnw import request_human_reverse_dnw

    state = _base_state()
    broken_cm = MagicMock()
    broken_cm.__aenter__ = AsyncMock(side_effect=RuntimeError("network timeout"))
    broken_cm.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(_GET_SESSION, return_value=broken_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_reverse_dnw(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "request_human_reverse_dnw"
