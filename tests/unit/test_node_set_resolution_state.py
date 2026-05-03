"""Unit tests for src/agent/nodes/set_resolution_state.py

Spec references:
  - CLAUDE.md Phase 4 known issues item #1: insert set_resolution_state between
    verify_write and close_alert so close_alert never receives 'AGENT_PROCESSING'.
  - CLAUDE.md hard rule #5: every graph node writes an agent_alert_events row.
  - docs/prompts.md Phase 4 §8.

Behaviour under test:
  - Reads pending_bh_action, employee_reply_choice, hitl_queued_at, alert_state
    from the incoming state and maps them to the correct terminal resolution state.
  - Returns a dict with alert_state, current_node, error_message keys.
  - Calls write_audit_event exactly once with event_type='node.set_resolution_state'
    and metadata={"resolved_to": <value>}.
  - On DB / audit exception: returns error dict, never raises.

All DB interactions are mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Module-level patch targets
# ---------------------------------------------------------------------------

_NODE_MODULE = "src.agent.nodes.set_resolution_state"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"
_SESSION_PATH = f"{_NODE_MODULE}.get_tenant_session"

# ---------------------------------------------------------------------------
# Shared test identifiers
# ---------------------------------------------------------------------------

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()
_PLACEMENT_ID = uuid.uuid4()

# All recognised pending_bh_action values (from state.py docstring).
_ALL_BH_ACTIONS = [
    "apply_charge_hold",
    "release_charge_hold",
    "update_placement_end_date",
    "update_placement_status",
    "add_placement_note",
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _base_state(**overrides) -> dict:
    """Return a minimal valid state dict for set_resolution_state."""
    base = {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "placement_id": _PLACEMENT_ID,
        "alert_state": "AGENT_PROCESSING",
        "current_node": "verify_write",
        "retry_count": 0,
        "employee_reply_choice": None,
        "pending_bh_action": None,
        "hitl_queued_at": None,
    }
    base.update(overrides)
    return base


def _make_mock_session() -> MagicMock:
    session = MagicMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    return session


def _make_session_ctx(session: MagicMock | None = None):
    """Return an async context manager that yields the given mock session."""
    _session = session or _make_mock_session()

    @asynccontextmanager
    async def _ctx(_tenant_id):
        yield _session

    return _ctx, _session


def _get_audit_event_type(audit_mock: AsyncMock) -> str | None:
    """Extract the event_type keyword arg from the first write_audit_event call."""
    assert audit_mock.called, "write_audit_event was never called"
    args, kwargs = audit_mock.call_args
    # Signature: write_audit_event(session, tenant_id, alert_id, event_type, ...)
    return kwargs.get("event_type") or (args[3] if len(args) > 3 else None)


def _get_audit_metadata(audit_mock: AsyncMock) -> dict | None:
    """Extract the metadata keyword arg from the first write_audit_event call."""
    assert audit_mock.called, "write_audit_event was never called"
    args, kwargs = audit_mock.call_args
    return kwargs.get("metadata") or (args[4] if len(args) > 4 else None)


# ---------------------------------------------------------------------------
# Test 1 — EMPLOYEE_CORRECTED when employee_reply_choice == "1"
# ---------------------------------------------------------------------------


async def test_employee_corrected_when_reply_is_1() -> None:
    """employee_reply_choice='1' must resolve to EMPLOYEE_CORRECTED."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(employee_reply_choice="1")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "EMPLOYEE_CORRECTED"
    assert result["error_message"] is None


# ---------------------------------------------------------------------------
# Test 2 — AGENT_AUTO_RESOLVED when any BH write completed
# ---------------------------------------------------------------------------


async def test_agent_auto_resolved_when_bh_write_completed() -> None:
    """A completed BH write (pending_bh_action set) must resolve to AGENT_AUTO_RESOLVED."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(pending_bh_action="update_placement_status")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "AGENT_AUTO_RESOLVED"
    assert result["error_message"] is None


# ---------------------------------------------------------------------------
# Test 3 — AGENT_AUTO_RESOLVED for every valid BH action (parametrized)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bh_action", _ALL_BH_ACTIONS)
async def test_agent_auto_resolved_for_each_bh_action(bh_action: str) -> None:
    """Every pending_bh_action value must map to AGENT_AUTO_RESOLVED."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(pending_bh_action=bh_action)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "AGENT_AUTO_RESOLVED", (
        f"bh_action={bh_action!r} did not resolve to AGENT_AUTO_RESOLVED"
    )


# ---------------------------------------------------------------------------
# Test 4 — EMPLOYEE_CORRECTED when employee says already submitted (choice "2")
# ---------------------------------------------------------------------------


async def test_employee_corrected_when_reply_is_2() -> None:
    """employee_reply_choice='2' (already submitted) must resolve to EMPLOYEE_CORRECTED.

    Priority 2b fires before the old priority-4 hitl_queued_at + choice-2 case,
    so EMPLOYEE_CORRECTED wins even when hitl_queued_at is also set.
    """
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(
        employee_reply_choice="2",
        pending_bh_action=None,
        hitl_queued_at=None,
    )

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "EMPLOYEE_CORRECTED"
    assert result["error_message"] is None


async def test_employee_corrected_choice_2_takes_priority_over_hitl_queued() -> None:
    """choice '2' + hitl_queued_at set — EMPLOYEE_CORRECTED wins (priority 2b > priority 4)."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(
        hitl_queued_at="2026-05-01T12:00:00",
        employee_reply_choice="2",
        pending_bh_action=None,
    )

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "EMPLOYEE_CORRECTED"
    assert result["error_message"] is None


# ---------------------------------------------------------------------------
# Test 5 — MANUALLY_RESOLVED on full escalation (hitl set, no BH write, reply != "2")
# ---------------------------------------------------------------------------


async def test_manually_resolved_when_full_escalation() -> None:
    """hitl_queued_at set + no BH write + reply != '2' must resolve to MANUALLY_RESOLVED."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(
        hitl_queued_at="2026-05-01T12:00:00",
        pending_bh_action=None,
        employee_reply_choice="3",
    )

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "MANUALLY_RESOLVED"
    assert result["error_message"] is None


# ---------------------------------------------------------------------------
# Test 6 — PERMANENT_EXCEPTION passthrough
# ---------------------------------------------------------------------------


async def test_permanent_exception_passthrough() -> None:
    """alert_state='PERMANENT_EXCEPTION' already set upstream must pass through unchanged."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(alert_state="PERMANENT_EXCEPTION")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "PERMANENT_EXCEPTION"
    assert result["error_message"] is None


# ---------------------------------------------------------------------------
# Test 7 — CYCLE_EXCEPTION passthrough
# ---------------------------------------------------------------------------


async def test_cycle_exception_passthrough() -> None:
    """alert_state='CYCLE_EXCEPTION' already set upstream must pass through unchanged."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(alert_state="CYCLE_EXCEPTION")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "CYCLE_EXCEPTION"
    assert result["error_message"] is None


# ---------------------------------------------------------------------------
# Test 8 — Fallback to MANUALLY_RESOLVED when no condition matches
# ---------------------------------------------------------------------------


async def test_fallback_is_manually_resolved() -> None:
    """With no matching fields, the safe fallback must be MANUALLY_RESOLVED."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    # alert_state is the generic in-flight value; no other signals are set.
    state = _base_state(
        alert_state="AGENT_PROCESSING",
        employee_reply_choice=None,
        pending_bh_action=None,
        hitl_queued_at=None,
    )

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "MANUALLY_RESOLVED"
    assert result["error_message"] is None


# ---------------------------------------------------------------------------
# Test 9 — EMPLOYEE_CORRECTED wins over pending_bh_action (priority)
# ---------------------------------------------------------------------------


async def test_employee_corrected_takes_priority_over_pending_bh_action() -> None:
    """When both employee_reply_choice='1' and pending_bh_action are set,
    EMPLOYEE_CORRECTED must win — employee intent takes higher priority."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(
        employee_reply_choice="1",
        pending_bh_action="update_placement_status",
    )

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert result["alert_state"] == "EMPLOYEE_CORRECTED"


# ---------------------------------------------------------------------------
# Test 10 — Returned dict has the required keys
# ---------------------------------------------------------------------------


async def test_returns_correct_keys() -> None:
    """Returned dict must contain exactly alert_state, current_node, error_message."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(employee_reply_choice="1")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await set_resolution_state(state)

    assert "alert_state" in result
    assert "current_node" in result
    assert "error_message" in result
    assert result["current_node"] == "set_resolution_state"


# ---------------------------------------------------------------------------
# Test 11 — Never raises on DB error
# ---------------------------------------------------------------------------


async def test_never_raises_on_db_error() -> None:
    """If the DB session raises, set_resolution_state must return an error dict,
    never propagate the exception."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    error_session = _make_mock_session()
    error_session.execute = AsyncMock(side_effect=RuntimeError("db connection lost"))
    ctx, _ = _make_session_ctx(error_session)
    state = _base_state(employee_reply_choice="1")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock(side_effect=RuntimeError("db connection lost"))),
    ):
        result = await set_resolution_state(state)

    assert isinstance(result, dict)
    assert result.get("error_message") is not None
    assert "db connection lost" in result["error_message"]


# ---------------------------------------------------------------------------
# Test 12 — Audit event is written with correct event_type and metadata
# ---------------------------------------------------------------------------


async def test_audit_event_written() -> None:
    """write_audit_event must be called once with event_type='node.set_resolution_state'
    and metadata containing resolved_to key matching the returned alert_state."""
    from src.agent.nodes.set_resolution_state import set_resolution_state

    ctx, _session = _make_session_ctx()
    state = _base_state(employee_reply_choice="1")
    audit_mock = AsyncMock()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        result = await set_resolution_state(state)

    audit_mock.assert_called_once()
    assert _get_audit_event_type(audit_mock) == "node.set_resolution_state"

    metadata = _get_audit_metadata(audit_mock)
    assert metadata is not None, "write_audit_event must receive a metadata dict"
    assert "resolved_to" in metadata, "metadata must contain 'resolved_to' key"
    assert metadata["resolved_to"] == result["alert_state"]
