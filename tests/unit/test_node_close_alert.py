"""Unit tests for src/agent/nodes/close_alert.py

Spec: CLAUDE.md — terminal node that transitions agent_alerts.state to a
resolution state, writes a mandatory audit event, and never raises.

Behaviour under test:
  - Opens get_tenant_session(state["tenant_id"])
  - Updates agent_alerts.state to the resolution value
  - Writes audit event with event_type='node.close_alert'
  - Returns {"alert_state": <final_state>, "current_node": "close_alert", "error_message": None}
  - DB exception → returns error dict, never raises

All DB interactions are mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_NODE_MODULE = "src.agent.nodes.close_alert"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"
_SESSION_PATH = f"{_NODE_MODULE}.get_tenant_session"

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()
_PLACEMENT_ID = uuid.uuid4()


def _base_state(alert_state: str = "RESOLVED") -> dict:
    return {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "placement_id": _PLACEMENT_ID,
        "alert_state": alert_state,
        "current_node": "some_prior_node",
        "retry_count": 0,
    }


def _make_session_ctx(session: MagicMock | None = None):
    """Return a mock async context manager that yields the given session."""
    _session = session or _make_mock_session()

    @asynccontextmanager
    async def _ctx(_tenant_id):
        yield _session

    return _ctx, _session


def _make_mock_session() -> MagicMock:
    session = MagicMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    return session


# ---------------------------------------------------------------------------
# Test 1 — successful close: returned dict has correct keys
# ---------------------------------------------------------------------------


async def test_close_alert_returns_correct_keys_on_success() -> None:
    """Successful close must return alert_state, current_node, error_message=None."""
    from src.agent.nodes.close_alert import close_alert

    ctx, _session = _make_session_ctx()
    state = _base_state("RESOLVED")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await close_alert(state)

    assert "alert_state" in result
    assert result["current_node"] == "close_alert"
    assert result["error_message"] is None


async def test_close_alert_returned_alert_state_is_a_resolution_state() -> None:
    """The returned alert_state must reflect a closed/resolved status, not an
    in-flight status like 'WAITING_REPLY'."""
    from src.agent.nodes.close_alert import close_alert

    ctx, _session = _make_session_ctx()
    state = _base_state("RESOLVED")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await close_alert(state)

    # The returned state must NOT be an in-flight state.
    in_flight_states = {"WAITING_REPLY", "OPEN", "PENDING"}
    assert result["alert_state"] not in in_flight_states, (
        f"close_alert returned in-flight state: {result['alert_state']!r}"
    )


async def test_close_alert_updates_db_state() -> None:
    """close_alert must execute at least one DB statement — the state update."""
    from src.agent.nodes.close_alert import close_alert

    ctx, session = _make_session_ctx()
    state = _base_state("RESOLVED")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        await close_alert(state)

    session.execute.assert_called()


# ---------------------------------------------------------------------------
# Test 2 — audit event written
# ---------------------------------------------------------------------------


async def test_close_alert_writes_audit_event_once() -> None:
    """write_audit_event must be called exactly once."""
    from src.agent.nodes.close_alert import close_alert

    ctx, _session = _make_session_ctx()
    state = _base_state("RESOLVED")
    audit_mock = AsyncMock()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await close_alert(state)

    audit_mock.assert_called_once()


async def test_close_alert_audit_event_type_is_correct() -> None:
    """The audit event_type must be 'node.close_alert'."""
    from src.agent.nodes.close_alert import close_alert

    ctx, _session = _make_session_ctx()
    state = _base_state("RESOLVED")
    audit_mock = AsyncMock()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await close_alert(state)

    _assert_audit_event_type(audit_mock, "node.close_alert")


# ---------------------------------------------------------------------------
# Test 3 — DB exception returns error dict
# ---------------------------------------------------------------------------


async def test_close_alert_db_exception_returns_error_dict() -> None:
    """A DB exception must be caught and returned as error_message — never raised."""
    from src.agent.nodes.close_alert import close_alert

    error_session = _make_mock_session()
    error_session.execute.side_effect = RuntimeError("connection refused")
    ctx, _ = _make_session_ctx(error_session)
    state = _base_state("RESOLVED")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await close_alert(state)

    assert result.get("error_message") is not None
    assert "connection refused" in result["error_message"]


async def test_close_alert_never_raises_on_db_error() -> None:
    """No exception must propagate from close_alert regardless of DB failures."""
    from src.agent.nodes.close_alert import close_alert

    error_session = _make_mock_session()
    error_session.execute.side_effect = Exception("unexpected db error")
    ctx, _ = _make_session_ctx(error_session)
    state = _base_state("RESOLVED")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        # Must not raise at all.
        result = await close_alert(state)

    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# Test 4 — audit exception also does not propagate
# ---------------------------------------------------------------------------


async def test_close_alert_never_raises_on_audit_error() -> None:
    """Even if write_audit_event raises, close_alert must return an error dict."""
    from src.agent.nodes.close_alert import close_alert

    ctx, _session = _make_session_ctx()
    state = _base_state("RESOLVED")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock(side_effect=Exception("audit table full"))),
    ):
        result = await close_alert(state)

    assert isinstance(result, dict)
    # Either succeeded before audit or returned error — must not raise.


# ---------------------------------------------------------------------------
# Test 5 — close_alert uses the tenant_id from state (RLS scope)
# ---------------------------------------------------------------------------


async def test_close_alert_opens_session_with_correct_tenant_id() -> None:
    """get_tenant_session must be called with state['tenant_id'] to enforce RLS."""
    from src.agent.nodes.close_alert import close_alert

    tenant_id = uuid.uuid4()
    state = _base_state("RESOLVED")
    state["tenant_id"] = tenant_id

    captured_tenant_ids: list = []

    @asynccontextmanager
    async def _recording_ctx(_tid):
        captured_tenant_ids.append(_tid)
        session = _make_mock_session()
        yield session

    with (
        patch(_SESSION_PATH, new=_recording_ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        await close_alert(state)

    assert len(captured_tenant_ids) >= 1
    assert captured_tenant_ids[0] == tenant_id


# ---------------------------------------------------------------------------
# Test 6 — different resolution states are accepted
# ---------------------------------------------------------------------------


async def test_close_alert_accepts_escalated_state() -> None:
    """close_alert should accept any resolution state, including 'ESCALATED'."""
    from src.agent.nodes.close_alert import close_alert

    ctx, _session = _make_session_ctx()
    state = _base_state("ESCALATED")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await close_alert(state)

    assert result["error_message"] is None
    assert result["current_node"] == "close_alert"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _assert_audit_event_type(mock: AsyncMock, expected_type: str) -> None:
    assert mock.called, "write_audit_event was not called"
    args, kwargs = mock.call_args
    event_type_value = kwargs.get("event_type") or (args[2] if len(args) > 2 else None)
    assert event_type_value == expected_type, (
        f"Expected event_type={expected_type!r}, got {event_type_value!r}"
    )
