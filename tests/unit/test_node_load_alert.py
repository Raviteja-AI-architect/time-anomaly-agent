"""Unit tests for src/agent/nodes/load_alert.py

Spec references:
  - CLAUDE.md hard rule #5: every graph node writes an agent_alert_events row.
  - CLAUDE.md hard rule #6: idempotency — safe to re-run on same inputs.
  - Node spec: load_alert opens a tenant-scoped DB session, queries agent_alerts,
    returns a state-patch dict, writes an audit event, and NEVER raises.

All DB and audit interactions are mocked — these are pure unit tests (no Postgres).

Column mapping from agent_alerts → TimeAnomalyAlertState:
  placement_id  → placement_id
  alert_type    → alert_type
  severity      → severity
  state         → alert_state
  pay_period_end → period_end_date
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import date
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Shared test fixtures / constants
# ---------------------------------------------------------------------------

TENANT_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
ALERT_ID = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
PLACEMENT_ID = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
PERIOD_END = date(2025, 4, 27)


def _make_db_row(
    *,
    placement_id: uuid.UUID = PLACEMENT_ID,
    alert_type: str = "A1",
    severity: str = "MEDIUM",
    state: str = "detected",
    pay_period_end: date = PERIOD_END,
) -> MagicMock:
    """Return a MagicMock that stands in for a SQLAlchemy Row from agent_alerts."""
    row = MagicMock()
    row.placement_id = placement_id
    row.alert_type = alert_type
    row.severity = severity
    row.state = state
    row.pay_period_end = pay_period_end
    return row


def _base_state(
    alert_id: uuid.UUID = ALERT_ID,
    tenant_id: uuid.UUID = TENANT_ID,
) -> dict[str, Any]:
    """Minimal TimeAnomalyAlertState that load_alert requires on entry."""
    return {
        "alert_id": alert_id,
        "tenant_id": tenant_id,
    }


def _make_session_mock(fetchone_return: Any) -> MagicMock:
    """Return a mock AsyncSession whose execute().fetchone() returns the given value."""
    result_mock = MagicMock()
    result_mock.fetchone = MagicMock(return_value=fetchone_return)

    session = MagicMock()
    session.execute = AsyncMock(return_value=result_mock)
    return session


def _patch_get_tenant_session(session_mock: MagicMock):
    """Return a patch context manager that replaces get_tenant_session with an
    asynccontextmanager that yields session_mock."""

    @asynccontextmanager
    async def _fake_get_tenant_session(tenant_id):  # noqa: ANN001
        yield session_mock

    return patch(
        "src.agent.nodes.load_alert.get_tenant_session",
        new=_fake_get_tenant_session,
    )


def _patch_write_audit_event() -> tuple[Any, AsyncMock]:
    """Return (patch-object, AsyncMock) for write_audit_event."""
    audit_mock = AsyncMock(return_value=None)
    patcher = patch("src.agent.nodes.load_alert.write_audit_event", new=audit_mock)
    return patcher, audit_mock


# ---------------------------------------------------------------------------
# Test 1 — happy path: returned dict matches the DB row columns
# ---------------------------------------------------------------------------


async def test_load_alert_returns_state_from_db() -> None:
    """When agent_alerts row is found, the returned dict must contain placement_id,
    alert_type, severity, alert_state, and period_end_date populated from the row."""
    from src.agent.nodes.load_alert import load_alert

    row = _make_db_row(
        placement_id=PLACEMENT_ID,
        alert_type="A2",
        severity="HIGH",
        state="escalated",
        pay_period_end=PERIOD_END,
    )
    session_mock = _make_session_mock(fetchone_return=row)
    audit_patcher, _ = _patch_write_audit_event()

    with _patch_get_tenant_session(session_mock), audit_patcher:
        result = await load_alert(_base_state())

    assert result["placement_id"] == PLACEMENT_ID, (
        f"placement_id mismatch: expected {PLACEMENT_ID}, got {result.get('placement_id')}"
    )
    assert result["alert_type"] == "A2", (
        f"alert_type mismatch: expected 'A2', got {result.get('alert_type')!r}"
    )
    assert result["severity"] == "HIGH", (
        f"severity mismatch: expected 'HIGH', got {result.get('severity')!r}"
    )
    assert result["alert_state"] == "escalated", (
        f"alert_state mismatch: expected 'escalated', got {result.get('alert_state')!r}"
    )
    assert result["period_end_date"] == PERIOD_END, (
        f"period_end_date mismatch: expected {PERIOD_END}, got {result.get('period_end_date')}"
    )


# ---------------------------------------------------------------------------
# Test 2 — current_node is always set to 'load_alert'
# ---------------------------------------------------------------------------


async def test_load_alert_sets_current_node() -> None:
    """Regardless of outcome, the returned dict must set current_node='load_alert'
    so the graph can track which node last ran."""
    from src.agent.nodes.load_alert import load_alert

    row = _make_db_row()
    session_mock = _make_session_mock(fetchone_return=row)
    audit_patcher, _ = _patch_write_audit_event()

    with _patch_get_tenant_session(session_mock), audit_patcher:
        result = await load_alert(_base_state())

    assert result.get("current_node") == "load_alert", (
        f"current_node must be 'load_alert', got {result.get('current_node')!r}"
    )


# ---------------------------------------------------------------------------
# Test 3 — successful load clears any prior error_message
# ---------------------------------------------------------------------------


async def test_load_alert_clears_error_message() -> None:
    """When the row is found and no exception occurs, error_message must be None
    so that a previous error from an earlier retry does not persist in state."""
    from src.agent.nodes.load_alert import load_alert

    row = _make_db_row()
    session_mock = _make_session_mock(fetchone_return=row)
    audit_patcher, _ = _patch_write_audit_event()

    state = _base_state()
    state["error_message"] = "some previous error"  # simulates prior retry failure

    with _patch_get_tenant_session(session_mock), audit_patcher:
        result = await load_alert(state)

    assert "error_message" in result, "error_message key must be present in returned dict"
    assert result["error_message"] is None, (
        f"error_message must be None on success, got {result['error_message']!r}"
    )


# ---------------------------------------------------------------------------
# Test 4 — audit event is written with event_type='node.load_alert'
# ---------------------------------------------------------------------------


async def test_load_alert_writes_audit_event() -> None:
    """write_audit_event must be called exactly once with event_type='node.load_alert',
    the correct tenant_id, and the correct alert_id before the node returns."""
    from src.agent.nodes.load_alert import load_alert

    row = _make_db_row()
    session_mock = _make_session_mock(fetchone_return=row)
    audit_patcher, audit_mock = _patch_write_audit_event()

    with _patch_get_tenant_session(session_mock), audit_patcher:
        await load_alert(_base_state())

    assert audit_mock.call_count == 1, (
        f"write_audit_event must be called exactly once, got {audit_mock.call_count}"
    )

    _, kwargs = audit_mock.call_args
    # Accept positional or keyword invocation
    all_args = dict(zip(
        ["session", "tenant_id", "alert_id", "event_type"],
        audit_mock.call_args.args,
    ))
    all_args.update(audit_mock.call_args.kwargs)

    assert all_args.get("event_type") == "node.load_alert", (
        f"event_type must be 'node.load_alert', got {all_args.get('event_type')!r}"
    )
    assert all_args.get("tenant_id") == TENANT_ID, (
        f"tenant_id passed to audit must be {TENANT_ID}, got {all_args.get('tenant_id')}"
    )
    assert all_args.get("alert_id") == ALERT_ID, (
        f"alert_id passed to audit must be {ALERT_ID}, got {all_args.get('alert_id')}"
    )


# ---------------------------------------------------------------------------
# Test 5 — alert not found: error_message contains the alert_id string
# ---------------------------------------------------------------------------


async def test_load_alert_alert_not_found_returns_error() -> None:
    """When fetchone() returns None, the returned dict must set error_message to a
    string that contains the alert_id so the graph can surface a useful message."""
    from src.agent.nodes.load_alert import load_alert

    session_mock = _make_session_mock(fetchone_return=None)
    audit_patcher, _ = _patch_write_audit_event()

    with _patch_get_tenant_session(session_mock), audit_patcher:
        result = await load_alert(_base_state())

    assert "error_message" in result, "error_message key must be present when alert not found"
    assert result["error_message"] is not None, (
        "error_message must not be None when alert is not found"
    )
    assert str(ALERT_ID) in result["error_message"], (
        f"error_message must contain the alert_id string '{ALERT_ID}', "
        f"got {result['error_message']!r}"
    )


# ---------------------------------------------------------------------------
# Test 6 — alert not found does NOT raise an exception
# ---------------------------------------------------------------------------


async def test_load_alert_not_found_does_not_raise() -> None:
    """A missing alert must never cause load_alert to raise. The graph relies on
    error_message in the returned dict to route to the error edge."""
    from src.agent.nodes.load_alert import load_alert

    session_mock = _make_session_mock(fetchone_return=None)
    audit_patcher, _ = _patch_write_audit_event()

    try:
        with _patch_get_tenant_session(session_mock), audit_patcher:
            result = await load_alert(_base_state())
    except Exception as exc:  # noqa: BLE001
        pytest.fail(
            f"load_alert raised {type(exc).__name__} when alert was not found: {exc}"
        )

    # Sanity: we still got a dict back
    assert isinstance(result, dict), f"Expected dict return value, got {type(result)}"


# ---------------------------------------------------------------------------
# Test 7 — DB exception: error_message is set to the exception string
# ---------------------------------------------------------------------------


async def test_load_alert_exception_returns_error_message() -> None:
    """When session.execute raises an arbitrary exception, the returned dict must
    set error_message to str(exception) so the graph can log and route accordingly."""
    from src.agent.nodes.load_alert import load_alert

    boom = RuntimeError("DB connection lost")
    session_mock = MagicMock()
    session_mock.execute = AsyncMock(side_effect=boom)
    audit_patcher, _ = _patch_write_audit_event()

    with _patch_get_tenant_session(session_mock), audit_patcher:
        result = await load_alert(_base_state())

    assert "error_message" in result, "error_message key must be present after exception"
    assert result["error_message"] is not None, (
        "error_message must not be None after an exception"
    )
    assert "DB connection lost" in result["error_message"], (
        f"error_message must contain the exception text, got {result['error_message']!r}"
    )


# ---------------------------------------------------------------------------
# Test 8 — DB exception does NOT raise out of load_alert
# ---------------------------------------------------------------------------


async def test_load_alert_exception_does_not_raise() -> None:
    """load_alert must catch all exceptions internally and return a dict with
    error_message set. It must never propagate exceptions to the LangGraph runner."""
    from src.agent.nodes.load_alert import load_alert

    boom = Exception("unexpected failure")
    session_mock = MagicMock()
    session_mock.execute = AsyncMock(side_effect=boom)
    audit_patcher, _ = _patch_write_audit_event()

    try:
        with _patch_get_tenant_session(session_mock), audit_patcher:
            result = await load_alert(_base_state())
    except Exception as exc:  # noqa: BLE001
        pytest.fail(
            f"load_alert propagated {type(exc).__name__} instead of catching it: {exc}"
        )

    assert isinstance(result, dict), f"Expected dict return value, got {type(result)}"
    assert result.get("current_node") == "load_alert", (
        "current_node must be 'load_alert' even when an exception is caught"
    )
