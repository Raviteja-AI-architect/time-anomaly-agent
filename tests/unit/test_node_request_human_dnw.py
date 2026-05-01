"""Unit tests for src/agent/nodes/request_human_dnw.py

Spec reference: CLAUDE.md hard rule #8
  "BTE actions are always HITL. No exceptions, ever. The agent never logs into BTE."

Action authority split:
  "HITL only (no automation): mark timesheet DNW in BTE"
  "The agent prepares a deeplink + recommended action, queues it in the dashboard."

Behavior under test:
  - alert_state is set to 'HITL_PENDING'.
  - hitl_request_id is a valid UUID.
  - hitl_recommended_action contains "DNW".
  - hitl_deeplink_url is a non-empty string.
  - hitl_queued_at is an ISO datetime string.
  - Audit event written with event_type='node.request_human_dnw'.
  - NO import from src.bullhorn — BTE is HITL-only, zero Bullhorn API calls.
  - Unexpected exception → error dict, never raises.

All DB interaction is mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import subprocess
import uuid
from datetime import date, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agent.state import TimeAnomalyAlertState

# ---------------------------------------------------------------------------
# Module-level patch targets
# ---------------------------------------------------------------------------

_MODULE = "src.agent.nodes.request_human_dnw"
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
        "alert_state": "DETECTED",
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


def test_request_human_dnw_has_no_bullhorn_import() -> None:
    """The request_human_dnw node must NEVER import from src.bullhorn.
    This is a hard architectural constraint (CLAUDE.md rule #8 — BTE is HITL-only).
    Grep the source file directly to enforce the boundary at the source level."""
    node_path = (
        "/Users/jacksparrow/SANBOX_WORK/time-anomaly-agent"
        "/src/agent/nodes/request_human_dnw.py"
    )
    result = subprocess.run(
        ["grep", "-n", "from src.bullhorn", node_path],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0, (
        "request_human_dnw.py imports from src.bullhorn — this violates the HITL-only "
        f"boundary for BTE actions. Offending lines:\n{result.stdout}"
    )


# ---------------------------------------------------------------------------
# Test 1 — alert_state set to HITL_PENDING
# ---------------------------------------------------------------------------


async def test_request_human_dnw_sets_alert_state_hitl_pending() -> None:
    """The node must set alert_state='HITL_PENDING' to signal the graph router."""
    from src.agent.nodes.request_human_dnw import request_human_dnw

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_dnw(state)

    assert result["alert_state"] == "HITL_PENDING"


# ---------------------------------------------------------------------------
# Test 2 — hitl_request_id is a valid UUID
# ---------------------------------------------------------------------------


async def test_request_human_dnw_hitl_request_id_is_uuid() -> None:
    """hitl_request_id must be a UUID instance (or UUID-parseable string) — used
    as the primary key for the HITL queue entry."""
    from src.agent.nodes.request_human_dnw import request_human_dnw

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_dnw(state)

    rid = result["hitl_request_id"]
    # Accept both UUID objects and UUID-formatted strings.
    if isinstance(rid, str):
        rid = uuid.UUID(rid)  # will raise if not a valid UUID
    assert isinstance(rid, uuid.UUID), f"hitl_request_id is not a UUID: {rid!r}"


# ---------------------------------------------------------------------------
# Test 3 — hitl_recommended_action contains "DNW"
# ---------------------------------------------------------------------------


async def test_request_human_dnw_recommended_action_contains_dnw() -> None:
    """hitl_recommended_action must contain the string 'DNW' so the dashboard can
    display a meaningful action label to the human reviewer."""
    from src.agent.nodes.request_human_dnw import request_human_dnw

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_dnw(state)

    action = result["hitl_recommended_action"]
    assert isinstance(action, str), f"hitl_recommended_action is not a str: {action!r}"
    assert "DNW" in action, (
        f"hitl_recommended_action must contain 'DNW', got: {action!r}"
    )


# ---------------------------------------------------------------------------
# Test 4 — hitl_deeplink_url is a non-empty string
# ---------------------------------------------------------------------------


async def test_request_human_dnw_deeplink_url_is_non_empty_string() -> None:
    """hitl_deeplink_url must be a non-empty string — the human clicks this link
    to navigate directly to the timesheet in BTE."""
    from src.agent.nodes.request_human_dnw import request_human_dnw

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_dnw(state)

    url = result["hitl_deeplink_url"]
    assert isinstance(url, str), f"hitl_deeplink_url is not a str: {url!r}"
    assert len(url) > 0, "hitl_deeplink_url must not be empty"


# ---------------------------------------------------------------------------
# Test 5 — hitl_queued_at is an ISO datetime string
# ---------------------------------------------------------------------------


async def test_request_human_dnw_queued_at_is_iso_string() -> None:
    """hitl_queued_at must be an ISO-format datetime string so the dashboard can
    display and sort by queue time."""
    from datetime import datetime

    from src.agent.nodes.request_human_dnw import request_human_dnw

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_dnw(state)

    queued_at = result["hitl_queued_at"]
    assert isinstance(queued_at, str), f"hitl_queued_at is not a str: {queued_at!r}"
    # Must parse as a valid ISO datetime — raises ValueError if malformed.
    parsed = datetime.fromisoformat(queued_at)
    assert parsed is not None


# ---------------------------------------------------------------------------
# Test 6 — audit event written with correct event_type
# ---------------------------------------------------------------------------


async def test_request_human_dnw_writes_audit_event_with_correct_type() -> None:
    """write_audit_event must be called exactly once with
    event_type='node.request_human_dnw'."""
    from src.agent.nodes.request_human_dnw import request_human_dnw

    state = _base_state()
    session_cm = _make_session_cm()
    audit_mock = AsyncMock()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=audit_mock),
    ):
        await request_human_dnw(state)

    audit_mock.assert_called_once()
    call_args, call_kwargs = audit_mock.call_args
    all_values = list(call_args) + list(call_kwargs.values())
    assert "node.request_human_dnw" in all_values, (
        f"write_audit_event not called with event_type='node.request_human_dnw'. "
        f"Call: {audit_mock.call_args}"
    )


# ---------------------------------------------------------------------------
# Test 7 — exception returns error dict, never raises
# ---------------------------------------------------------------------------


async def test_request_human_dnw_exception_returns_error_dict_never_raises() -> None:
    """An unexpected exception inside the node must be caught and returned as an
    error dict. The node must NEVER propagate exceptions."""
    from src.agent.nodes.request_human_dnw import request_human_dnw

    state = _base_state()
    broken_cm = MagicMock()
    broken_cm.__aenter__ = AsyncMock(side_effect=RuntimeError("db timeout"))
    broken_cm.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(_GET_SESSION, return_value=broken_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await request_human_dnw(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "request_human_dnw"
